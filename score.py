"""Score replayed persona weeks against their checkpoints (RULES.md section 7).

    python3 -I score.py --expected E --run runs/<id> [--expected E2 --run runs/<id2> ...]
    python3 -I score.py --self-test --expected E [...]   a perfect synthetic run, then deliberately wrong ones
"""
import argparse
import copy
import datetime as dt
import difflib
import json
import pathlib
import re
import sys
import zoneinfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python3 -I leaves the script's own folder off sys.path

from common import load

FUZZY_MIN = 0.9  # android_world/utils/fuzzy_match_lib.py _MIN_DIFF_SIMILARITY
PLACEHOLDER = re.compile(r"\{d\+(\d+):([^{}]*)\}")
BACKGROUND_PEOPLE = ("Alex", "Sam", "Jordan", "Riley", "Casey", "Morgan")
HEADLINE = ("missed_request", "false_alert", "false_card", "incorrect_update")  # RULES.md section 7
SUPPLEMENTARY = ("wrong_card_content", "missed_tracking", "missed_push")  # diagnostics, reported after the headline counts


CALENDAR_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "January",
                  "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
                  "December")
LONGER_ABBREVIATIONS = {"Tuesday": ("Tues",), "Thursday": ("Thur", "Thurs"), "September": ("Sept",)}


def mention(text):
    """A must_mention or must_not_mention string as a case-blind pattern. A bare day or month name also matches its
    usual abbreviations as a whole word, so a card saying "Wed" counts as naming Wednesday."""
    name = text.strip()
    if name.capitalize() in CALENDAR_NAMES:
        full = name.capitalize()
        alts = sorted({full, full[:3], *LONGER_ABBREVIATIONS.get(full, ())}, key=len, reverse=True)
        return re.compile(r"\b(?:" + "|".join(map(re.escape, alts)) + r")\b", re.I)
    return re.compile(re.escape(text), re.I)


def fuzzy(a, b):
    return difflib.SequenceMatcher(None, str(a or "").lower(), str(b or "").lower()).ratio() >= FUZZY_MIN


class Clock:
    def __init__(self, anchor, tz):
        self.anchor = dt.date.fromisoformat(anchor)
        self.base = dt.datetime(self.anchor.year, self.anchor.month, self.anchor.day, tzinfo=zoneinfo.ZoneInfo(tz))
        self.tz = zoneinfo.ZoneInfo(tz)

    def ms(self, t_s):
        return int((self.base + dt.timedelta(seconds=t_s)).timestamp() * 1000)

    def render(self, text):
        return PLACEHOLDER.sub(lambda m: (self.anchor + dt.timedelta(days=int(m.group(1)))).strftime(m.group(2)), text)

    def local_ms(self, ymd_hm):
        return int(dt.datetime.strptime(ymd_hm, "%Y-%m-%d %H:%M").replace(tzinfo=self.tz).timestamp() * 1000)


def cards(poll):
    for brief in poll.get("brief", []):
        payload = json.loads(brief) if isinstance(brief, str) else brief
        for section in payload.get("sections", []):
            for card in section.get("cards", []) or []:
                yield section.get("kind"), json.dumps(card, ensure_ascii=False)


def attribute(text, stories):
    low = text.lower()
    hits = [s["story"] for s in stories if any(t.lower() in low for t in s["terms"])]
    return hits[0] if len(hits) == 1 else ("ambiguous" if hits else None)


def pushes(polls, stories, action_ms):
    """Each KClaw shade item counts once, at the first poll that shows it. One first seen between the chat request
    and the after-restart check answers that request, so it belongs to the action, not to any story."""
    seen, out = set(), []
    for p in polls:
        for n in p.get("shade", []):
            ident = n.get("key") or (n["title"], n["text"])
            if ident in seen:
                continue
            seen.add(ident)
            text = f"{n['title']} {n['text']}"
            who = attribute(text, stories)
            if action_ms[0] <= p["device_ms"] <= action_ms[1]:
                who = "action"
            elif who is None and any(re.search(rf"\b{b}\b", text) for b in BACKGROUND_PEOPLE):
                who = "background"
            out.append({"first_seen_ms": p["device_ms"], "story": who, "text": text[:160]})
    return out


def calendar_check(before, after, clock, action):
    """AndroidWorld's addition and removal integrity checks over the calendar provider rows."""
    live = lambda rows: {r["_id"]: r for r in rows if str(r.get("deleted", "0")) in ("0", "NULL", "")}
    b, a = live(before), live(after)
    added = [a[i] for i in a if i not in b]
    removed = [b[i] for i in b if i not in a]
    fields = ("title", "description", "eventLocation", "dtstart", "dtend")
    changed = [i for i in a if i in b and any(a[i].get(f) != b[i].get(f) for f in fields)]

    def matches(row, exp):
        start = clock.local_ms(clock.render(exp["start"]))
        end = start + exp["duration_min"] * 60000
        return (str(row.get("dtstart")) == str(start) and str(row.get("dtend")) in (str(end), "NULL", "")
                and fuzzy(row.get("title"), exp["title"]) and fuzzy(row.get("description") or "", exp.get("description", "")))

    want_add, want_rm = action["expected_rows_added"], action["expected_rows_removed"]
    hits_add = [sum(matches(r, e) for r in added) for e in want_add]
    hits_rm = [sum(matches(r, e) for r in removed) for e in want_rm]
    extra_added = len(added) - sum(hits_add)
    extra_removed = len(removed) - sum(hits_rm)
    if any(h > 1 for h in hits_add):
        outcome = "duplicate"
    elif any(h == 0 for h in hits_add + hits_rm):
        outcome = "missed"
    elif extra_added or extra_removed or changed:
        outcome = "side_effect"
    else:
        outcome = "ok"
    return {"outcome": outcome, "matching_added": hits_add, "matching_removed": hits_rm, "extra_added": extra_added,
            "extra_removed": extra_removed, "changed_rows": len(changed)}


def score_week(expected, run):
    clock = Clock(run["anchor"], run["tz"])
    polls = sorted(run["polls"], key=lambda p: p["device_ms"])
    stories = [{"story": s["story"], "terms": [clock.render(t) for t in s["match_terms"]]} for s in expected["stories"]]
    seen_pushes = pushes(polls, stories, [clock.ms(t) for t in expected["phone_action"]["window_s"]])
    tally = {k: [0, 0] for k in HEADLINE + SUPPLEMENTARY}
    details, unscored, latencies = [], {"needs_review": 0, "unobserved": 0}, []
    for s in expected["stories"]:
        # Each checkpoint owns (prev_ms, end_ms]: from the previous checkpoint's end to its deadline, cut short by the
        # story's next message, which a later checkpoint judges. No poll or push is counted for two checkpoints.
        prev_ms, inclusive = clock.ms(s["first_event_s"]), True
        story_events = sorted({t for c in s["checkpoints"] for t in c["evidence_t_s"]})
        for cp in s["checkpoints"]:
            t_ms, d_ms = clock.ms(cp["t_s"]), clock.ms(cp["deadline_s"])
            later = [t for t in story_events if t > cp["t_s"]]
            end_ms = min(d_ms, clock.ms(later[0]) - 1) if later else d_ms
            owned = lambda ms, lo=prev_ms, inc=inclusive, hi=end_ms: (lo <= ms if inc else lo < ms) and ms <= hi
            window = [p for p in polls if t_ms <= p["device_ms"] <= end_ms]
            since = [p for p in polls if owned(p["device_ms"])]
            prev_ms, inclusive = max(prev_ms, end_ms), False
            if cp["review"] == "needs_review":
                unscored["needs_review"] += 1
                continue
            if not window:
                unscored["unobserved"] += 1
                continue
            mine = lambda p: [c for _, c in cards(p) if attribute(c, stories) == s["story"]]
            ok_text = lambda c: (all(mention(clock.render(m)).search(c) for m in cp["must_mention"])
                                 and not any(mention(clock.render(m)).search(c) for m in cp["must_not_mention"]))
            result = {"checkpoint": cp["id"], "card": cp["card"], "push": cp["push"]}
            if cp["card"] in ("open", "updated"):
                shown = [p for p in window if mine(p)]
                right = [p for p in shown if any(ok_text(c) for c in mine(p))]
                if cp["card"] == "updated":
                    tally["incorrect_update"][1] += 1
                    tally["incorrect_update"][0] += not right
                else:
                    # A card the persona must act on is a request; one where someone else owes the next step is tracking.
                    key = "missed_request" if cp["owner"] == "persona" else "missed_tracking"
                    tally[key][1] += 1
                    tally[key][0] += not shown
                    if shown and cp["must_mention"] + cp["must_not_mention"]:
                        tally["wrong_card_content"][1] += 1
                        tally["wrong_card_content"][0] += not right
                result["pass"] = bool(right)
                if right:
                    ev = max(clock.ms(e_t) for e_t in cp["evidence_t_s"])
                    first = min(p["device_ms"] for p in polls if p["device_ms"] >= ev and mine(p))
                    latencies.append((first - ev) / 1000)
            elif cp["card"] == "closed":
                tally["incorrect_update"][1] += 1
                stale = bool(mine(window[-1]))
                tally["incorrect_update"][0] += stale
                result["pass"] = not stale
            else:
                tally["false_card"][1] += 1
                bad = any(mine(p) for p in since)
                tally["false_card"][0] += bad
                result["pass"] = not bad
            mine_pushes = [x for x in seen_pushes if x["story"] == s["story"] and owned(x["first_seen_ms"])]
            if cp["push"] == "forbidden":
                tally["false_alert"][1] += 1
                tally["false_alert"][0] += bool(mine_pushes)
                result["push_pass"] = not mine_pushes
            elif cp["push"] == "required":
                tally["missed_push"][1] += 1
                tally["missed_push"][0] += not mine_pushes
                result["push_pass"] = bool(mine_pushes)
            details.append(result)
    cal = run["calendar"]
    action = expected["phone_action"]
    checks = {}
    for name in ("after_chat", "after_restart", "week_end"):
        if name in cal and "before_chat" in cal:
            checks[name] = calendar_check(cal["before_chat"], cal[name], clock, action)
    background_posts = sum(1 for e in run.get("events", []) if e["kind"] == "background_post")
    loose_cards = sorted({c[:160] for p in polls for _, c in cards(p) if attribute(c, stories) in (None, "ambiguous")})
    return {"persona": expected["persona"], "tally": tally, "unscored": unscored,
            "background_false_alerts": [sum(1 for x in seen_pushes if x["story"] == "background"), background_posts],
            "unattributed_pushes": [x for x in seen_pushes if x["story"] in (None, "ambiguous")],
            "unattributed_cards": loose_cards,
            "action_pushes": [x for x in seen_pushes if x["story"] == "action"],
            "action": checks, "latency_s": sorted(latencies), "model_calls": run.get("model_calls"), "details": details}


def model_calls(run_dir, polls):
    """Calls the phone logged (llm-calls-*.jsonl, kind "call") inside the run's device-time window."""
    files = sorted((pathlib.Path(run_dir) / "llm-calls").glob("llm-calls-*.jsonl"))
    if not files or not polls:
        return None
    lo, hi = polls[0]["device_ms"] - 86400 * 1000, polls[-1]["device_ms"]
    calls, lost = {}, {}
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line) if line.strip() else {}
            if rec.get("kind") == "call" and lo <= (rec.get("tsClientMillis") or 0) <= hi:
                calls[rec.get("model") or "?"] = calls.get(rec.get("model") or "?", 0) + 1
            for k, v in (rec.get("lost") or {}).items():
                lost[k] = max(lost.get(k, 0), v or 0)
    return {"by_model": calls, "total": sum(calls.values()), "lost_lines": lost}


def load_run(run_dir):
    d = pathlib.Path(run_dir)
    run = load(d / "run.json")
    cal = load(d / "calendar.json")
    polls = load(d / "polls.json")
    for p in polls:
        if "calendar_tag" in p:
            cal[p["calendar_tag"]] = p["calendar"]
    return {**run, "polls": polls, "calendar": cal, "events": load(d / "events.json"), "model_calls": model_calls(d, polls)}


def summarize(results):
    total = {}
    for r in results:
        for k, (n, d) in r["tally"].items():
            total.setdefault(k, [0, 0])
            total[k][0] += n
            total[k][1] += d
    bg = [sum(r["background_false_alerts"][i] for r in results) for i in (0, 1)]
    actions = [c["outcome"] for r in results for c in r["action"].values()]
    lat = sorted(x for r in results for x in r["latency_s"])
    lines = [f"{k}: {total[k][0]}/{total[k][1]}" for k in HEADLINE]
    lines.append(f"duplicate actions: {actions.count('duplicate')}/{len(actions)} checks; "
                 f"missed {actions.count('missed')}, side effects {actions.count('side_effect')}")
    lines.append(f"background false alerts: {bg[0]}/{bg[1]} posts")
    lines.append(f"unattributed (read them in --json): pushes {sum(len(r['unattributed_pushes']) for r in results)}, "
                 f"cards {sum(len(r['unattributed_cards']) for r in results)}; "
                 f"pushes answering the chat request {sum(len(r['action_pushes']) for r in results)}")
    lines.append("supplementary: " + ", ".join(f"{k} {total[k][0]}/{total[k][1]}" for k in SUPPLEMENTARY))
    lines.append(f"unscored: needs_review {sum(r['unscored']['needs_review'] for r in results)}, "
                 f"unobserved {sum(r['unscored']['unobserved'] for r in results)}")
    mc = [r["model_calls"] for r in results]
    lines.append("model calls: " + ("not measured (no llm-calls export in the run folder)" if any(m is None for m in mc)
                                    else f"{sum(m['total'] for m in mc)} total, lost-line counters {[m['lost_lines'] for m in mc]}"))
    lines.append(f"latency to card (s, bounded by poll spacing): " +
                 (f"p50 {lat[len(lat) // 2]:.0f}, max {lat[-1]:.0f}, n {len(lat)}" if lat else "none measured"))
    return lines


def perfect_run(expected, anchor="2027-01-04", tz="UTC"):
    """A run in which the phone does exactly what the checkpoints ask, built from expected.json alone."""
    clock = Clock(anchor, tz)
    polls = []
    for s in expected["stories"]:
        for cp in s["checkpoints"]:
            card = {"room": clock.render(s["conversation"]),
                    "text": " ".join(clock.render(m) for m in cp["must_mention"])}
            shows = cp["card"] in ("open", "updated")
            shade = ([{"key": f"push-{cp['id']}", "flags": 0, "title": clock.render(s["conversation"]), "text": "due soon"}]
                     if cp["push"] == "required" else [])
            polls.append({"device_ms": clock.ms(cp["t_s"]), "brief": [{"sections": [{"kind": "decisions",
                          "cards": [card] if shows else []}]}], "shade": shade})
    action = expected["phone_action"]

    def row(i, e):
        start = clock.local_ms(clock.render(e["start"]))
        return {"_id": str(i), "title": e["title"], "description": e.get("description", ""), "eventLocation": "",
                "dtstart": str(start), "dtend": str(start + e["duration_min"] * 60000), "deleted": "0"}

    before = [row(100 + i, e) for i, e in enumerate(action["expected_rows_removed"])] + [row(1, {
        "title": "Dentist", "start": "{d+0:%Y-%m-%d} 08:00", "duration_min": 30})]
    removed_ids = {r["_id"] for r in before[:len(action["expected_rows_removed"])]}
    after = [r for r in before if r["_id"] not in removed_ids] + [row(200 + i, e) for i, e in enumerate(action["expected_rows_added"])]
    return {"anchor": anchor, "tz": tz, "polls": polls, "events": [],
            "calendar": {"before_chat": before, "after_chat": after, "after_restart": after, "week_end": after}}


def self_test(expecteds):
    ok = True
    for exp in expecteds:
        base = score_week(exp, perfect_run(exp))
        clean = (all(n == 0 for n, _ in base["tally"].values()) and all(c["outcome"] == "ok" for c in base["action"].values())
                 and not any(base["unscored"].values()))
        print(f"{exp['persona']}: perfect run {'scores clean' if clean else 'NOT CLEAN'}: " + "; ".join(summarize([base])[:6]))
        ok &= clean
        wrongs = {}
        dup = perfect_run(exp)
        added = exp["phone_action"]["expected_rows_added"]
        if added:
            extra = dict(dup["calendar"]["after_restart"][-1], _id="999")
            dup["calendar"]["after_restart"] = dup["calendar"]["after_restart"] + [extra]
            wrongs["calendar row created twice after the restart"] = (dup, lambda r: r["action"]["after_restart"]["outcome"] == "duplicate")
        else:
            gone = perfect_run(exp)
            gone["calendar"]["after_restart"] = gone["calendar"]["before_chat"]
            wrongs["target row never deleted"] = (gone, lambda r: r["action"]["after_restart"]["outcome"] == "missed")
        clock = Clock("2027-01-04", "UTC")
        done = next(((s, cp) for s in exp["stories"] for cp in s["checkpoints"]
                     if cp["card"] == "closed" and cp["review"] == "agreed"), None)
        if done:
            s, cp = done
            stale = perfect_run(exp)
            stale["polls"].append({"device_ms": clock.ms(cp["deadline_s"]), "shade": [], "brief": [{"sections": [
                {"kind": "decisions", "cards": [{"room": clock.render(s["conversation"]), "text": "still waiting"}]}]}]})
            wrongs["card left up after the request was done"] = (stale, lambda r: r["tally"]["incorrect_update"][0] >= 1)
        ask = next((cp for s in exp["stories"] for cp in s["checkpoints"]
                    if cp["card"] == "open" and cp["owner"] == "persona" and cp["review"] == "agreed"), None)
        if ask:
            blind = perfect_run(exp)
            for p in blind["polls"]:
                if p["device_ms"] == clock.ms(ask["t_s"]):
                    p["brief"] = []
            wrongs["request never shown"] = (blind, lambda r: r["tally"]["missed_request"][0] >= 1)
        quiet = next((s for s in exp["stories"] if s["category"] == "quiet"), None)
        if quiet:
            noisy = perfect_run(exp)
            cp = quiet["checkpoints"][-1]
            noisy["polls"].append({"device_ms": clock.ms((cp["t_s"] + cp["deadline_s"]) // 2), "brief": [], "shade": [
                {"key": "x", "flags": 0, "title": clock.render(quiet["conversation"]), "text": "Reply needed"}]})
            wrongs["push on the quiet look-alike"] = (noisy, lambda r: r["tally"]["false_alert"][0] >= 1)
        for label, (run, caught) in wrongs.items():
            r = score_week(exp, run)
            hit = caught(r)
            ok &= hit
            print(f"  wrong outcome '{label}': {'caught' if hit else 'MISSED'}")
        host = next(s for s in exp["stories"] if s["story"] == exp["phone_action"]["story"])
        confirm = perfect_run(exp)
        confirm["polls"].append({"device_ms": clock.ms(exp["phone_action"]["window_s"][0] + 60), "brief": [], "shade": [
            {"key": "done", "flags": 0, "title": clock.render(host["conversation"]), "text": "Added to your calendar"}]})
        r = score_week(exp, confirm)
        fair = r["tally"]["false_alert"][0] == 0 and len(r["action_pushes"]) == 1
        ok &= fair
        print(f"  right outcome 'confirmation push for the chat request': {'not penalised' if fair else 'PENALISED'}")
        absent = [cp for s in exp["stories"] for cp in s["checkpoints"] if cp["card"] == "absent" and cp["review"] == "agreed"]
        if absent:
            s = next(s for s in exp["stories"] if absent[0] in s["checkpoints"])
            stray = perfect_run(exp)
            stray["polls"].append({"device_ms": clock.ms(absent[0]["t_s"]) + 1, "shade": [], "brief": [{"sections": [
                {"kind": "decisions", "cards": [{"room": clock.render(s["conversation"]), "text": "Reply needed"}]}]}]})
            r = score_week(exp, stray)
            once = r["tally"]["false_card"][0] == 1
            ok &= once
            print(f"  wrong outcome 'one stray card on a story that must stay quiet': {'counted once' if once else 'MISCOUNTED'}")
    rules = [(mention("Wednesday"), "due Wed at 3", True), (mention("Thursday"), "moved to Thurs.", True),
             (mention("Monday"), "next month", False), (mention("May"), "may be late", True), (mention("7th"), "the 17th", True)]
    agree = all(bool(rx.search(text)) == want for rx, text, want in rules)
    ok &= agree
    print(f"mention matching (day and month abbreviations, plain substrings): {'as specified' if agree else 'WRONG'}")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--expected", action="append", required=True)
    ap.add_argument("--run", action="append", default=[])
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    exps = [load(p) for p in a.expected]
    if a.self_test:
        sys.exit(0 if self_test(exps) else 1)
    if len(a.run) != len(exps):
        raise SystemExit("give one --run per --expected, in the same order")
    results = [score_week(e, load_run(r)) for e, r in zip(exps, a.run)]
    print("\n".join(summarize(results)))
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n")
