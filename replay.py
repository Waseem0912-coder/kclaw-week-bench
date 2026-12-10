"""Replay one persona's week on the reference test phone and record what the phone showed.

    python3 -I replay.py plan --week W --expected E --anchor 2027-01-04 [--tz Asia/Seoul]   prints every device command
    python3 -I replay.py run  --week W --expected E --serial SERIAL --apk APK --out runs/<id> [--operator]

Nothing from expected.json reaches the phone: the driver reads only checkpoint times from it, to know when to look.
Fast replay jumps the device clock (root, auto-time off) between events. The overnight segment runs at real speed.
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import shlex
import subprocess
import sys
import time
import zoneinfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python3 -I leaves the script's own folder off sys.path

from common import dump, load, sha256_file

PKG = "com.kclaw.agent"
INPUT_ACTIVITY = f"{PKG}/.ui.KClawInputActivity"
SNOOZE_MS = 7 * 86400 * 1000
SETTLE_S = 20
PLACEHOLDER = re.compile(r"\{d\+(\d+):([^{}]*)\}")
CAL_FIELDS = "_id:calendar_id:title:description:eventLocation:dtstart:dtend:duration:allDay:deleted"
SQL_CARDS = ("SELECT b.payload_json FROM current_brief c JOIN brief_versions b ON b.version_id = c.version_id "
             "WHERE c.singleton_id = 1;")
SQL_ITEMS = "SELECT json_object('key', stable_key, 'state', state, 'due_at', due_at, 'payload', json(payload_json)) FROM attention_items;"
SQL_PUSHES = ("SELECT json_object('binding', binding_id, 'channel', channel, 'state', state, 'created_at', created_at, "
              "'updated_at', updated_at, 'key', delivery_key) FROM delivery_bindings;")


def render(text, anchor):
    return PLACEHOLDER.sub(lambda m: (anchor + dt.timedelta(days=int(m.group(1)))).strftime(m.group(2)), text)


def flat(text):
    return " ".join(text.split())


class Phone:
    """Every device effect goes through here, so `plan` prints exactly what `run` would execute."""

    def __init__(self, serial, dry):
        self.serial, self.dry, self.log, self.label = serial, dry, [], "setup"

    def sh(self, cmd, root=False):
        if root:
            cmd = f"su 0 sh -c {shlex.quote(cmd)}"
        self.log.append(cmd)
        if self.dry:
            print(f"{self.label}  $ {cmd}")
            return ""
        r = subprocess.run(["adb", "-s", self.serial, "shell", cmd], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError(f"{cmd}: {r.stderr.strip() or r.stdout.strip()}")
        return r.stdout

    def set_clock(self, epoch_ms):
        self.sh(f"cmd alarm set-time {epoch_ms}", root=True)

    def sqlite(self, db, sql):
        return self.sh(f"run-as {PKG} sqlite3 -readonly databases/{db} {shlex.quote(sql)}")


def post_mail(phone, e, history, anchor):
    """Mail arrives as a messaging-style notification for its conversation, carrying the thread so far."""
    conv = flat(render(e["conversation"], anchor))
    args = ["cmd", "notification", "post", "-S", "messaging", "--conversation", conv]
    for m in history[-8:]:
        body = flat(render(m["body"], anchor))
        sender = "" if m["from"]["is_persona"] else m["from"]["name"]
        args += ["--message", f"{sender}:{body}"]
    args += [f"wb-{e['story']}", flat(render(e["subject"], anchor))]
    phone.sh(" ".join(shlex.quote(a) for a in args))


def post_background(phone, e):
    if e["category"] == "messaging":
        args = ["cmd", "notification", "post", "-S", "messaging", "--conversation", e["sender"],
                "--message", f"{e['sender']}:{e['text']}", e["tag"], e["sender"]]
    else:
        args = ["cmd", "notification", "post", "-t", e["category"].replace("_", " ").title(), e["tag"], e["text"]]
    phone.sh(" ".join(shlex.quote(a) for a in args))


def snooze_tag(phone, tag):
    """The shell has no cancel; a week-long snooze removes the item from the shade and the listener sees a removal."""
    out = phone.sh("dumpsys notification --noredact")
    for key in re.findall(r"key=(0\|com\.android\.shell\|[^|\s]+\|" + re.escape(tag) + r"\|\d+)", out):
        phone.sh(f"cmd notification snooze --for {SNOOZE_MS} {shlex.quote(key)}")


def user_chat(phone, text, operator):
    phone.sh(f"am start -n {INPUT_ACTIVITY} -a android.intent.action.SEND -t text/plain "
             f"--es android.intent.extra.TEXT {shlex.quote(text)}")
    if operator:
        input(f"Tap Send in Eevee's input box for: {text!r}, then press Enter here. ")
    else:
        phone.sh("input keyevent 66")


def restart(phone):
    pids = phone.sh(f"pidof {PKG}").split() or (["<pid>"] if phone.dry else [])
    for pid in pids:
        phone.sh(f"kill -9 {pid}", root=True)
    if not phone.dry:
        time.sleep(30)
        if not phone.sh(f"pidof {PKG}").strip():
            phone.sh(f"am start -n {PKG}/.ui.HomeActivity")
            time.sleep(10)
    return pids


def calendar(phone):
    out = phone.sh(f"content query --uri content://com.android.calendar/events --projection {CAL_FIELDS}")
    rows = []
    for line in out.splitlines():
        if line.startswith("Row:"):
            row = dict(re.findall(r"(\w+)=(.*?)(?=, \w+=|$)", line.split(" ", 2)[2]))
            rows.append(row)
    return rows


def shade(phone):
    out = phone.sh("dumpsys notification --noredact")
    items = []
    for block in re.split(r"\n\s*NotificationRecord\(", out)[1:]:
        if f"pkg={PKG} " not in block[:300]:
            continue
        key = re.search(r"key=(\S+?):", block)
        flags = re.search(r"flags=0x([0-9a-f]+)", block)
        title = re.search(r"android\.title=\S+ \((.*?)\)\n", block)
        text = re.search(r"android\.(?:bigText|text)=\S+ \((.*?)\)\n", block)
        items.append({"key": key.group(1) if key else None, "flags": int(flags.group(1), 16) if flags else 0,
                      "title": title.group(1) if title else "", "text": text.group(1) if text else ""})
    return [i for i in items if not i["flags"] & 0x42]  # drop ongoing and foreground-service records


def observe(phone, poll_id, device_ms, reason):
    def rows(db, sql):
        return [json.loads(x) for x in phone.sqlite(db, sql).splitlines() if x.strip().startswith(("{", "["))]
    return {"poll": poll_id, "device_ms": device_ms, "reason": reason,
            "brief": rows("katchup.db", SQL_CARDS), "attention_items": rows("katchup.db", SQL_ITEMS),
            "delivery_bindings": rows("katchup.db", SQL_PUSHES), "shade": shade(phone)}


def schedule(expected):
    """Only the times at which to look. No expected value is read here."""
    times = set()
    for s in expected["stories"]:
        for cp in s["checkpoints"]:
            times.update((cp["t_s"], cp["deadline_s"]))
    return sorted(times)


def drive(args, phone):
    week, expected = load(args.week), load(args.expected)
    tz = zoneinfo.ZoneInfo(args.tz)
    anchor = dt.date.fromisoformat(args.anchor)
    if anchor.weekday() != 0:
        raise SystemExit("--anchor must be a Monday")
    base = dt.datetime(anchor.year, anchor.month, anchor.day, tzinfo=tz)
    at = lambda t_s: int((base + dt.timedelta(seconds=t_s)).timestamp() * 1000)
    out = pathlib.Path(args.out) if args.out else None
    events_log, polls = [], []
    looks = schedule(expected)
    action = expected["phone_action"]
    grace = 60 * action["deadline_min"]
    calendar_looks = {e["t_s"] + grace: f"after_{e['kind'].replace('user_', '')}"
                      for e in week["events"] if e["kind"] in ("user_chat", "restart")}
    look_at = sorted(set(looks) | set(calendar_looks) | {week["events"][-1]["t_s"] + 3600})
    phone.sh("settings put global auto_time 0")
    calendar_before = calendar(phone)
    for r in week["fixture"]["calendar_rows"]:
        start = dt.datetime.strptime(render(r["start"], anchor), "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        phone.sh("content insert --uri content://com.android.calendar/events "
                 f"--bind calendar_id:i:{args.calendar_id} --bind title:s:{shlex.quote(r['title'])} "
                 f"--bind description:s:{shlex.quote(r.get('description', ''))} "
                 f"--bind dtstart:l:{int(start.timestamp() * 1000)} "
                 f"--bind dtend:l:{int((start + dt.timedelta(minutes=r['duration_min'])).timestamp() * 1000)} "
                 f"--bind eventTimezone:s:{args.tz}")
    calendar_fixture = calendar(phone)
    history, live, snap = {}, {}, {}
    real_time = None  # while set: nominal ms minus host ms, taken when the real-time segment began
    queue = sorted([(e["t_s"], 0, i) for i, e in enumerate(week["events"])] + [(t, 1, None) for t in look_at])
    for t_s, is_look, i in queue:
        phone.label = f"D{t_s // 86400} {t_s % 86400 // 3600:02d}:{t_s % 3600 // 60:02d}:{t_s % 60:02d}"
        if real_time is None:
            phone.set_clock(at(t_s))
        elif not phone.dry:
            time.sleep(max(0.0, (at(t_s) - real_time) / 1000 - time.time()))
        if is_look:
            if not phone.dry:
                time.sleep(SETTLE_S)
            p = observe(phone, len(polls), at(t_s), "scheduled")
            if t_s in calendar_looks:
                p["calendar"], p["calendar_tag"] = calendar(phone), calendar_looks[t_s]
            polls.append(p)
            continue
        e = week["events"][i]
        rec = {"id": e.get("id") or e.get("tag"), "kind": e["kind"], "t_s": t_s, "device_ms": at(t_s)}
        if e["kind"] == "mail":
            history.setdefault(e["story"], []).append(e)
            post_mail(phone, e, history[e["story"]], anchor)
        elif e["kind"] == "background_post":
            post_background(phone, e)
            live[e["tag"]] = True
        elif e["kind"] == "background_remove" and live.pop(e["tag"], None):
            snooze_tag(phone, e["tag"])
        elif e["kind"] == "background_window_end":
            for tag in e["tags"]:
                if live.pop(tag, None):
                    snooze_tag(phone, tag)
        elif e["kind"] == "user_chat":
            snap["before_chat"] = calendar(phone)
            user_chat(phone, render(e["text"], anchor), args.operator)
        elif e["kind"] == "restart":
            rec["killed_pids"] = restart(phone)
        elif e["kind"] == "real_time_begin":
            phone.sh("dumpsys battery unplug")  # USB charging would keep the phone out of doze all night
            real_time = at(t_s) - int(time.time() * 1000)
        elif e["kind"] == "real_time_end":
            rec["deviceidle"] = phone.sh("dumpsys deviceidle | grep -E 'mState|mLightState'").strip()
            phone.sh("dumpsys battery reset")
            real_time = None
        events_log.append(rec)
    snap["week_end"] = calendar(phone)
    if out:
        dump(out / "events.json", events_log)
        dump(out / "polls.json", polls)
        dump(out / "calendar.json", {"before_fixture": calendar_before, "after_fixture": calendar_fixture, **snap})
    created = {r["_id"] for r in snap["week_end"]} - {r["_id"] for r in calendar_before}
    for cid in sorted(created):
        phone.sh(f"content delete --uri content://com.android.calendar/events --where {shlex.quote('_id=' + cid)}")
    phone.sh("settings put global auto_time 1")


def device_identity(serial, apk):
    g = lambda p: subprocess.run(["adb", "-s", serial, "shell", "getprop", p], capture_output=True, text=True).stdout.strip()
    pkg = subprocess.run(["adb", "-s", serial, "shell", "dumpsys", "package", PKG], capture_output=True, text=True).stdout
    return {"serial": serial, "model": g("ro.product.model"), "fingerprint": g("ro.build.fingerprint"),
            "android": g("ro.build.version.release"), "timezone": g("persist.sys.timezone"),
            "apk_sha256": sha256_file(apk), "installed_version": (re.search(r"versionName=(\S+)", pkg) or [None, None])[1]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("plan", "run"))
    ap.add_argument("--week", required=True)
    ap.add_argument("--expected", required=True)
    ap.add_argument("--anchor", help="the Monday the week starts on (default: this week's Monday)")
    ap.add_argument("--tz", help="device time zone (run: read from the phone)")
    ap.add_argument("--serial", default="PLAN")
    ap.add_argument("--apk")
    ap.add_argument("--out")
    ap.add_argument("--calendar-id", default="1")
    ap.add_argument("--config", help="JSON describing the model and configuration under test")
    ap.add_argument("--operator", action="store_true", help="ask a person to tap Send for the chat request")
    a = ap.parse_args()
    today = dt.date.today()
    a.anchor = a.anchor or (today - dt.timedelta(days=today.weekday())).isoformat()
    if a.mode == "plan":
        a.tz, a.out = a.tz or "UTC", None
        drive(a, Phone(a.serial, dry=True))
    else:
        if not (a.apk and a.out and a.serial != "PLAN"):
            raise SystemExit("run needs --serial, --apk and --out")
        ident = device_identity(a.serial, a.apk)
        a.tz = a.tz or ident["timezone"]
        run = {"week": a.week, "week_sha256": sha256_file(a.week), "expected_sha256": sha256_file(a.expected),
               "anchor": a.anchor, "tz": a.tz, "device": ident, "speed": "fast, overnight segment real time",
               "config": load(a.config) if a.config else None, "started": dt.datetime.now(dt.timezone.utc).isoformat()}
        dump(pathlib.Path(a.out) / "run.json", run)
        drive(a, Phone(a.serial, dry=False))
        dump(pathlib.Path(a.out) / "run.json", {**run, "ended": dt.datetime.now(dt.timezone.utc).isoformat()})
