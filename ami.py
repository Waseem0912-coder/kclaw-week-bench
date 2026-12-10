"""AmI 2019 donor, week and window selection (RULES.md section 5)."""
import collections
import datetime as dt

from common import WEEKDAYS, personas_of, rank_key, ranked
from sources import ami_rows

UTC = dt.timezone.utc
PERIOD = (dt.datetime(2018, 12, 19, tzinfo=UTC), dt.datetime(2019, 5, 4, tzinfo=UTC))
WINDOW_HOURS = [(h, h + 2) for h in range(8, 20, 2)]
WINDOW_SECONDS = 7200
PICK = {0: "highest", 3: "highest", 1: "lower_median", 4: "lower_median", 6: "lower_median", 2: "lowest", 5: "lowest"}

# Package name fragments to a coarse category. The replay sees the category, never the package.
CATEGORY_RULES = (
    ("calls", ("dialer", "incallui", "telecom", ".phone")),
    ("messaging", ("whatsapp", "viber", "messeng", "orca", "telegram", "challegram", "mlite", "messaging", "mms", "sms", "skype", "hangouts", "signal", "imo", "kik", "slack", "discord")),
    ("email", ("gmail", "email", "outlook", "mail")),
    ("social", ("facebook.katana", "facebook.lite", "instagram", "twitter", "snapchat", "linkedin", "pinterest", "tumblr", "reddit", "thechive")),
    ("calendar", ("calendar",)),
    ("news_sports", ("sofascore", "score", "sport", "news", "zeropage", "nba")),
    ("games", ("games", "candycrush", "blizzard", "king.", "supercell", "rovio")),
    ("media", ("music", "spotify", "youtube", "video", "player", "radio", "podcast", "netflix")),
    ("system", ("android", "systemui", "mediatek", "samsung", "settings", "vending", "gms", "huawei", "xiaomi", "miui", "lge", "sonyericsson", "motorola", "oneplus", "launcher", "battery", "update", "download", "skydrive", "clean", "boost", "security", "bitdefender", "deskclock", "screenshot", "syncml", "appmanager", "vodafone", "cosmote", "wind", "ubicomp")),
)


def category(package):
    p = package.lower()
    for name, frags in CATEGORY_RULES:
        if any(f in p for f in frags):
            return name
    return "other"


def load_posts(cache=None):
    """Per donor, every post inside the collection period. Returns (posts_by_user, dropped_count)."""
    by_user, dropped = collections.defaultdict(list), 0
    lo, hi = (int(t.timestamp()) for t in PERIOD)
    for r in ami_rows(cache):
        t = int(r["timePosted"])
        if not lo <= t < hi:
            dropped += 1
            continue
        removed = int(r["timeRemoved"]) if r["timeRemoved"].lstrip("-").isdigit() else None
        by_user[r["user_id"]].append({
            "row": int(r["primid"]), "t": t, "removed": removed, "nid": r["nid"], "priority": r["priority"],
            "category": category(r["packageName"]), "ringer": r["ringerMode"], "screen": r["screen_state"],
            "interactive": r["interactive"], "idle": r["idle"],
        })
    for posts in by_user.values():
        posts.sort(key=lambda p: (p["t"], p["row"]))
    return by_user, dropped


def window_index(t):
    d = dt.datetime.fromtimestamp(t, UTC)
    for i, (a, b) in enumerate(WINDOW_HOURS):
        if a <= d.hour < b:
            return d.date(), i
    return d.date(), None


def occupancy(posts):
    occ = collections.defaultdict(list)
    for p in posts:
        day, w = window_index(p["t"])
        if w is not None:
            occ[(day, w)].append(p)
    return occ


def eligible_weeks(occ):
    days = collections.defaultdict(set)
    for day, w in occ:
        days[day].add(w)
    mondays = {d - dt.timedelta(days=d.weekday()) for d in days}
    return sorted(m for m in mondays if all(len(days.get(m + dt.timedelta(days=i), ())) >= 3 for i in range(7)))


def choose(weekday, day_windows):
    """day_windows: {window_index: post count} of one day's occupied windows. Window index order is start order."""
    asc = sorted(day_windows.items(), key=lambda kv: (kv[1], kv[0]))
    rule = PICK[weekday]
    if rule == "highest":
        top = max(c for _, c in asc)
        return min(w for w, c in asc if c == top), rule
    if rule == "lowest":
        return asc[0][0], rule
    return asc[(len(asc) - 1) // 2][0], rule


def select(cache=None):
    by_user, dropped = load_posts(cache)
    occ_by_user = {u: occupancy(p) for u, p in by_user.items()}
    weeks = {u: eligible_weeks(o) for u, o in occ_by_user.items()}
    eligible = [u for u, w in weeks.items() if w]
    donor_order = ranked("ami.donor", eligible)
    assignment = {u: ("validation" if i % 2 == 0 else "test") for i, u in enumerate(donor_order)}
    out = {
        "rules": "RULES.md section 5",
        "purposes": {"donor": "ami.donor", "week": "ami.week.<user_id>"},
        "timestamp_check": {
            "unit": "unix seconds", "period_utc": [PERIOD[0].isoformat(), PERIOD[1].isoformat()],
            "rows_dropped_outside_period": dropped,
            "rows_kept": sum(len(p) for p in by_user.values()),
            "first_kept_utc": dt.datetime.fromtimestamp(min(p[0]["t"] for p in by_user.values()), UTC).isoformat(),
            "last_kept_utc": dt.datetime.fromtimestamp(max(p[-1]["t"] for p in by_user.values()), UTC).isoformat(),
        },
        "donors_total": len(by_user),
        "donors_eligible": len(eligible),
        "eligible_weeks_per_donor": {u: len(weeks[u]) for u in sorted(eligible)},
        "donor_rank_order": donor_order,
        "donor_split_assignment": assignment,
        "shortfall": None,
        "personas": {},
    }
    for split in ("validation", "test"):
        pool = [u for u in donor_order if assignment[u] == split]
        names = personas_of(split)
        if len(pool) < len(names):
            out["shortfall"] = f"{split}: {len(pool)} eligible donors for {len(names)} personas"
        for persona, uid in zip(names, pool):
            out["personas"][persona] = persona_week(persona, uid, occ_by_user[uid], weeks[uid])
    return out


def persona_week(persona, uid, occ, weeks):
    purpose = f"ami.week.{uid}"
    week_order = ranked(purpose, [m.isoformat() for m in weeks])
    monday = dt.date.fromisoformat(week_order[0])
    days = []
    for i in range(7):
        day = monday + dt.timedelta(days=i)
        counts = {w: len(occ[(day, w)]) for w in range(len(WINDOW_HOURS)) if occ.get((day, w))}
        w, rule = choose(i, counts)
        start_h, end_h = WINDOW_HOURS[w]
        start = int(dt.datetime(day.year, day.month, day.day, start_h, tzinfo=UTC).timestamp())
        end = start + WINDOW_SECONDS
        posts = []
        for n, p in enumerate(occ[(day, w)]):
            removed = p["removed"]
            if removed is not None and p["t"] <= removed < end:
                removal = {"offset_s": removed - start, "observed": True}
            else:
                removal = {"observed": False, "reason": "at_or_after_window_end" if removed is not None and removed >= end else "missing_or_before_post"}
            posts.append({
                "seq": n, "source_row": p["row"], "offset_s": p["t"] - start, "category": p["category"],
                "nid": p["nid"], "priority": p["priority"], "ringer": p["ringer"], "screen": p["screen"],
                "interactive": p["interactive"], "idle": p["idle"], "removal": removal,
            })
        offs = [p["offset_s"] for p in posts]
        days.append({
            "day": i, "weekday": WEEKDAYS[i], "source_date_utc": day.isoformat(),
            "occupied_windows": {f"{WINDOW_HOURS[k][0]:02d}-{WINDOW_HOURS[k][1]:02d}": c for k, c in sorted(counts.items())},
            "rule": rule, "window_utc": f"{start_h:02d}:00-{end_h:02d}:00",
            "posts": posts,
            "stats": {
                "post_count": len(posts), "window_s": WINDOW_SECONDS,
                "first_to_last_s": (offs[-1] - offs[0]) if offs else 0,
                "removals_observed": sum(p["removal"]["observed"] for p in posts),
                "removals_unobserved": sum(not p["removal"]["observed"] for p in posts),
                "categories": dict(sorted(collections.Counter(p["category"] for p in posts).items())),
            },
        })
    return {
        "user_id": uid, "week_rank_purpose": purpose, "eligible_weeks": len(weeks),
        "week_rank_key": rank_key(purpose, monday.isoformat()), "week_monday_utc": monday.isoformat(),
        "days": days,
    }
