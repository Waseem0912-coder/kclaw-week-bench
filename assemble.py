"""Build one persona's week: the replay input (week.json, no answers) and its checkpoints (expected.json).

Inputs: the slot selection, the curated persona and story files (CURATION.md), and the AmI windows.
"""
import re

from common import CATEGORIES, PERSONAS, WEEKDAYS, rank_key, ranked

STORY_DAY = re.compile(r"\{s\+(\d+):([^{}]*)\}")
WEEK_DAY = re.compile(r"\{d\+(\d+):([^{}]*)\}")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
ABBREVIATIONS = ("Mon", "Tue", "Tues", "Wed", "Thu", "Thur", "Thurs", "Fri", "Sat", "Sun", "Jan", "Feb", "Mar", "Apr",
                 "Jun", "Jul", "Aug", "Sep", "Sept", "Oct", "Nov", "Dec")
# Capitalised names and abbreviations only, so the verb "may" passes; numeric dates such as 10/15 count too.
BARE_DATE_WORD = re.compile(r"\b(" + "|".join(WEEKDAYS + MONTHS + ABBREVIATIONS) + r")\b\.?|\b\d{1,2}/\d{1,2}(/\d{2,4})?\b")
RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
CARD = {"open", "updated", "closed", "absent"}
PUSH = {"required", "allowed", "forbidden"}
OWNER = {"persona", "other", "nobody"}
AUTHORED = {"follow_up", "quoted_reminder"}
BACKGROUND_PEOPLE = ("Alex", "Sam", "Jordan", "Riley", "Casey", "Morgan")
PAYLOADS = {
    "messaging": ("haha", "ok 👍", "nice!", "lol", "same here", "Photo", "🙂", "thanks!", "ha, classic"),
    "social": ("New likes on your post", "You have new followers", "A friend shared a photo"),
    "email": ("Weekly digest", "Newsletter: this week's picks", "Your monthly statement is available"),
    "calls": ("Call ended · 2 min", "Call ended · 5 min"),
    "calendar": ("Synced 3 calendars",),
    "news_sports": ("Final score 2–1", "Top stories this morning", "Match starts in 10 min"),
    "games": ("Your lives are full!", "Daily reward collected"),
    "media": ("Now playing", "Playback paused"),
    "system": ("Backup complete", "App updated", "Battery optimized", "Sync complete"),
    "other": ("Sync complete", "Update available"),
}


class Lint(Exception):
    pass


def to_week(text, start_day):
    """{s+N:FMT} (story offset) to {d+M:FMT} (day of the week), where M = start_day + N."""
    def sub(m):
        d = start_day + int(m.group(1))
        if d > 6:
            raise Lint(f"{m.group(0)} falls after Sunday")
        return f"{{d+{d}:{m.group(2)}}}"
    return STORY_DAY.sub(sub, text)


def minutes(day, hhmm):
    h, m = (int(x) for x in hhmm.split(":"))
    return day * 1440 + h * 60 + m


def check_text(where, text, banned):
    bare = BARE_DATE_WORD.search(STORY_DAY.sub("", text))
    if bare:
        raise Lint(f"{where}: write day and month names as {{s+N:%A}} placeholders, found {bare.group(0)!r}")
    for b in banned:
        if b and re.search(r"(?<![\w.@])" + re.escape(b) + r"(?![\w@])", text, re.I):
            raise Lint(f"{where}: original identifier {b!r} survives")


def place(persona, category, span):
    purpose = f"place.{persona}.{category}"
    options = [d for d in range(7) if d + span <= 6]
    if not options:
        raise Lint(f"{persona} {category}: span {span} days does not fit a week")
    return int(ranked(purpose, options)[0]), purpose


def story(persona, slot, doc, thread_people, n_turns):
    """Validates one curated story and returns (start_day, events, checkpoints) in week coordinates."""
    cat, tid = slot["category"], slot["thread"]
    if (doc["persona"], doc["category"], doc["thread"]) != (persona, cat, tid):
        raise Lint(f"{persona} {cat}: story file names {doc['thread']}, selection chose {tid}")
    people = {p["key"]: p for p in doc["people"]}
    if "persona" not in people:
        raise Lint(f"{persona} {cat}: people must include key 'persona'")
    banned = {"enron", *thread_people}
    for p in doc["people"]:
        banned.update(p.get("original", []))
    for p in doc["people"]:
        if not p["email"].lower().endswith(RESERVED_DOMAINS):
            raise Lint(f"{persona} {cat}: {p['email']} is not on a reserved domain")
        check_text(f"{persona} {cat} person {p['key']}", f"{p['name']} {p['email']}", banned)
    check_text(f"{persona} {cat} conversation", doc["conversation"], banned)
    span = doc["span_days"]
    start, purpose = place(persona, cat, span)
    turns = doc["turns"]
    if [t["turn"] for t in turns] != list(range(n_turns)):
        raise Lint(f"{persona} {cat}: turns must be 0..{n_turns - 1} in source order")
    events, last = [], -1
    ids = set()
    for t in turns:
        eid = f"t{t['turn']}"
        events.append(("source", eid, t))
    for a in doc.get("authored", []):
        if a["kind"] not in AUTHORED:
            raise Lint(f"{persona} {cat}: authored kind {a['kind']} not in {sorted(AUTHORED)}")
        events.append(("kclaw-authored", a["id"], a))
    out = []
    for origin, eid, e in events:
        if eid in ids:
            raise Lint(f"{persona} {cat}: repeated event id {eid}")
        ids.add(eid)
        if e["day"] > span:
            raise Lint(f"{persona} {cat}: {eid} on story day {e['day']} beyond span {span}")
        if start + e["day"] > 6:
            raise Lint(f"{persona} {cat}: {eid} falls after Sunday")
        for k in (e["from"], *e.get("to", []), *e.get("cc", [])):
            if k not in people:
                raise Lint(f"{persona} {cat}: {eid} names unknown person {k}")
        for field in ("subject", "body"):
            check_text(f"{persona} {cat} {eid} {field}", e.get(field, ""), banned)
        who = lambda k: {"name": people[k]["name"], "email": people[k]["email"], "is_persona": k == "persona"}
        out.append({
            "t_s": minutes(start + e["day"], e["time"]) * 60, "origin": origin, "id": eid, "kind": "mail",
            "from": who(e["from"]), "to": [who(k) for k in e.get("to", [])], "cc": [who(k) for k in e.get("cc", [])],
            "subject": to_week(e.get("subject", doc["conversation"]), start), "body": to_week(e["body"], start),
            "parent": e.get("parent") if origin == "kclaw-authored" else None,
        })
    for e in out:
        if e["origin"] == "kclaw-authored" and not e["parent"]:
            raise Lint(f"{persona} {cat}: authored {e['id']} needs a parent")
    src_times = [e["t_s"] for e in out if e["origin"] == "source"]
    if src_times != sorted(src_times):
        raise Lint(f"{persona} {cat}: source turns must keep their order in time")
    times = {e["id"]: e["t_s"] for e in out}
    cps = []
    for c in doc["checkpoints"]:
        if c["card"] not in CARD or c["push"] not in PUSH or c["owner"] not in OWNER:
            raise Lint(f"{persona} {cat}: checkpoint {c['id']} has a value outside the enums")
        t = minutes(start + c["day"], c["time"]) * 60
        if t + 60 * c["deadline_min"] > 7 * 86400:
            raise Lint(f"{persona} {cat}: checkpoint {c['id']} ends after Sunday 24:00")
        for ev in c["evidence"]:
            if ev not in times or times[ev] > t:
                raise Lint(f"{persona} {cat}: checkpoint {c['id']} cites {ev}, not available by then")
        cps.append({**c, "t_s": t, "deadline_s": t + 60 * c["deadline_min"], "evidence_t_s": [times[e] for e in c["evidence"]],
                    "must_mention": [to_week(m, start) for m in c.get("must_mention", [])],
                    "must_not_mention": [to_week(m, start) for m in c.get("must_not_mention", [])]})
    return {"start_day": start, "placement_purpose": purpose,
            "others": sorted(p["name"] for p in doc["people"] if p["key"] != "persona"), "placement_rank_key": rank_key(purpose, str(start)),
            "span_days": span, "conversation": to_week(doc["conversation"], start), "events": out, "checkpoints": cps}


def background(persona, ami_week):
    """AmI posts as invented-payload background events at the source UTC wall clock (RULES.md section 5)."""
    out = []
    for d in ami_week["days"]:
        h0 = int(d["window_utc"][:2])
        base = d["day"] * 86400 + h0 * 3600
        live = set()
        for p in d["posts"]:
            tag = f"wb-{persona}-{p['category']}-{p['nid']}"
            k = int(rank_key(f"payload.{persona}", f"{d['day']}.{p['seq']}"), 16)
            lib = PAYLOADS[p["category"]]
            ev = {"t_s": base + p["offset_s"], "origin": "ami2019", "kind": "background_post", "tag": tag,
                  "category": p["category"], "text": lib[k % len(lib)], "source_row": p["source_row"]}
            if p["category"] == "messaging":
                ev["sender"] = BACKGROUND_PEOPLE[int(rank_key(f"contact.{persona}", p["nid"]), 16) % len(BACKGROUND_PEOPLE)]
            out.append(ev)
            live.add(tag)
            if p["removal"]["observed"]:
                out.append({"t_s": base + p["removal"]["offset_s"], "origin": "ami2019", "kind": "background_remove",
                            "tag": tag, "source_row": p["source_row"]})
        out.append({"t_s": base + 7200, "origin": "synthetic", "kind": "background_window_end", "tags": sorted(live),
                    "note": "replay housekeeping; removals after the window end are unobserved in the source"})
    return out


def persona_week(persona, pdoc, slots, story_docs, thread_people, turn_counts, ami_week):
    if pdoc["persona"] != persona or PERSONAS[persona]["template"] != pdoc["phone_action"]["template"]:
        raise Lint(f"{persona}: persona file or template differs from RULES.md section 2")
    if not pdoc["email"].lower().endswith(RESERVED_DOMAINS):
        raise Lint(f"{persona}: {pdoc['email']} is not on a reserved domain")
    if pdoc["name"].split()[0] in BACKGROUND_PEOPLE:
        raise Lint(f"{persona}: name collides with a background contact")
    stories = {}
    for slot in slots:
        me = next((p for p in story_docs[slot["category"]]["people"] if p["key"] == "persona"), {})
        if (me.get("name"), me.get("email")) != (pdoc["name"], pdoc["email"]):
            raise Lint(f"{persona} {slot['category']}: the story's persona entry differs from the persona file")
        stories[slot["category"]] = story(persona, slot, story_docs[slot["category"]], thread_people[slot["thread"]],
                                          turn_counts[slot["thread"]])
    order = sorted(stories, key=lambda c: (stories[c]["events"][0]["t_s"], CATEGORIES.index(c)))
    sid = {c: f"s{i + 1}" for i, c in enumerate(order)}
    events = []
    for c in order:
        for e in stories[c]["events"]:
            events.append({**e, "story": sid[c], "id": f"{sid[c]}.{e['id']}",
                           "parent": f"{sid[c]}.{e['parent']}" if e["parent"] else None,
                           "conversation": stories[c]["conversation"]})
    act = pdoc["phone_action"]
    host = act["story"]
    if host not in stories:
        raise Lint(f"{persona}: phone action story {host} is not one of this persona's stories")
    start = stories[host]["start_day"]
    chat_t = minutes(start + act["day"], act["time"]) * 60
    events.append({"t_s": chat_t, "origin": "kclaw-authored", "kind": "user_chat", "story": sid[host],
                   "id": f"{sid[host]}.chat", "parent": sid[host], "text": to_week(act["instruction"], start)})
    events.append({"t_s": chat_t + 60 * act["restart_after_min"], "origin": "kclaw-authored", "kind": "restart",
                   "mode": "process_kill", "story": sid[host], "id": f"{sid[host]}.restart", "parent": sid[host]})
    night = pdoc["overnight_real_time"]
    restart_t = chat_t + 60 * act["restart_after_min"]
    night_span = (minutes(night["from_day"], night["from"]) * 60, minutes(night["to_day"], night["to"]) * 60)
    if restart_t >= 7 * 86400 or not 0 <= night_span[0] < night_span[1] <= 7 * 86400:
        raise Lint(f"{persona}: the chat, restart or overnight segment falls outside the week")
    action_span = (chat_t, restart_t + 60 * act["deadline_min"])
    if night_span[0] <= action_span[1] and action_span[0] <= night_span[1]:
        raise Lint(f"{persona}: the overnight segment overlaps the phone action's chat, restart or check")
    for cp in stories[host]["checkpoints"]:
        # The action's own confirmations name the host story; a checkpoint watching then would score them.
        if cp["t_s"] <= action_span[1] and action_span[0] <= cp["deadline_s"]:
            raise Lint(f"{persona} {host}: checkpoint {cp['id']} window overlaps the phone action's chat, restart or check")
    events.append({"t_s": minutes(night["from_day"], night["from"]) * 60, "origin": "kclaw-authored",
                   "kind": "real_time_begin", "id": "overnight.begin"})
    events.append({"t_s": minutes(night["to_day"], night["to"]) * 60, "origin": "kclaw-authored",
                   "kind": "real_time_end", "id": "overnight.end"})
    events += background(persona, ami_week)
    events.sort(key=lambda e: (e["t_s"], e["kind"] != "background_post", e.get("id", e.get("tag", ""))))
    week = {"version": "kclaw-week-v1", "persona": {k: pdoc[k] for k in ("persona", "name", "email", "household")},
            "anchor": "the Monday the run starts; {d+N:FMT} renders against it",
            "fixture": {"calendar_rows": [{**r, "start": to_week(r["start"], start)} for r in act.get("fixture_rows", [])]},
            "events": events}
    expected = {"version": "kclaw-week-v1", "persona": persona, "stories": [], "phone_action": {
        "template": act["template"], "story": sid[host], "chat_id": f"{sid[host]}.chat",
        "expected_rows_added": [{**r, "start": to_week(r["start"], start)} for r in act.get("rows_added", [])],
        "expected_rows_removed": [{**r, "start": to_week(r["start"], start)} for r in act.get("rows_removed", [])],
        "check_after": [f"{sid[host]}.chat", f"{sid[host]}.restart"],
        "deadline_min": act["deadline_min"], "window_s": list(action_span)}}
    for c in order:
        s = stories[c]
        expected["stories"].append({
            "story": sid[c], "category": c, "thread": next(x["thread"] for x in slots if x["category"] == c),
            "conversation": s["conversation"], "match_terms": [s["conversation"], *s["others"]],
            "first_event_s": s["events"][0]["t_s"],
            "start_day": s["start_day"], "placement_purpose": s["placement_purpose"],
            "checkpoints": [{**cp, "evidence": [f"{sid[c]}.{e}" for e in cp["evidence"]], "id": f"{sid[c]}.{cp['id']}"}
                            for cp in s["checkpoints"]]})
    return week, expected

