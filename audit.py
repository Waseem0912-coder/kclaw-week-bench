"""Cross-split overlap audit (RULES.md section 4). Any shared fact fails the build.

    python3 -I audit.py   checks the audit itself on the validation facts alone, with no test content
"""
import copy

KEYS = ("donor_ids", "source_rows", "threads", "story_groups", "households", "persona_names", "accounts",
        "derived_story_ids", "templates")


def facts(split, ami_personas, slots, weeks, expecteds, assignment):
    """The identity facts of one split's build. weeks and expecteds: {persona: week.json or expected.json}."""
    f = {k: set() for k in KEYS}
    for persona, a in ami_personas.items():
        f["donor_ids"].add(a["user_id"])
        if assignment.get(a["user_id"]) != split:
            f.setdefault("registry_violations", set()).add(f"{a['user_id']} assigned to {assignment.get(a['user_id'])}")
        for d in a["days"]:
            f["source_rows"].update(f"ami:{p['source_row']}" for p in d["posts"])
    for s in slots:
        f["threads"].add(s["thread"])
        f["story_groups"].add(s["group"])
        f["source_rows"].add(f"mailex:{s['thread']}")
        f["derived_story_ids"].add(f"story:{s['group']}")
    for persona, w in weeks.items():
        p = w["persona"]
        f["households"].add(p["household"])
        f["persona_names"].add(p["name"].lower())
        f["accounts"].add(p["email"].lower())
        for e in w["events"]:
            if e["kind"] == "mail":
                f["derived_story_ids"].add(f"conversation:{e['conversation'].lower()}")
                for who in (e["from"], *e["to"], *e["cc"]):
                    f["accounts"].add(who["email"].lower())
                    f["persona_names"].add(who["name"].lower())
    for e in expecteds.values():
        f["templates"].add(e["phone_action"]["template"])
    return {k: sorted(v) for k, v in f.items()}


def audit(val, test):
    shared = {k: sorted(set(val[k]) & set(test[k])) for k in KEYS}
    violations = sorted(set(val.get("registry_violations", [])) | set(test.get("registry_violations", [])))
    return {"pass": not any(shared.values()) and not violations,
            "checked": {k: [len(val[k]), len(test[k])] for k in KEYS},
            "shared_counts": {k: len(v) for k, v in shared.items()},
            "registry_violations": len(violations),
            "_shared": shared}


def public(result):
    """The audit result without the shared values themselves, safe to keep in the repository."""
    return {k: v for k, v in result.items() if not k.startswith("_")}


def self_test(val, test):
    """The audit must pass on the real facts and fail on a deliberately inserted duplicate of each kind."""
    clean = audit(val, test)
    caught = {}
    for k in KEYS:
        if not val[k]:
            caught[k] = "no value to duplicate"
            continue
        bad = copy.deepcopy(test)
        bad[k] = sorted(set(bad[k]) | {val[k][0]})
        caught[k] = "caught" if not audit(val, bad)["pass"] else "MISSED"
    return {"clean_pass": clean["pass"], "inserted_duplicate": caught,
            "ok": clean["pass"] and all(v != "MISSED" for v in caught.values())}


def demo(val):
    """Without test content: the audit must fail validation against itself, pass it against a renamed copy, and
    catch one inserted duplicate of every key."""
    renamed = {k: [f"renamed::{x}" for x in val[k]] for k in KEYS}
    itself, st = audit(val, val), self_test(val, renamed)
    print(f"validation against itself: {'PASS (wrong)' if itself['pass'] else 'FAIL, as it must'}; shared {itself['shared_counts']}")
    print(f"against a renamed copy: {'pass' if st['clean_pass'] else 'FAIL (wrong)'}; inserted duplicates {st['inserted_duplicate']}")
    return not itself["pass"] and st["ok"]


if __name__ == "__main__":
    import json
    import pathlib
    import sys
    facts_file = pathlib.Path(__file__).resolve().parent / "manifests" / "facts-validation.json"
    sys.exit(0 if demo(json.loads(facts_file.read_text(encoding="utf-8"))) else 1)
