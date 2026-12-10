"""Fill the four MailEx slots of each persona from ranked candidates and curator verdicts (RULES.md section 3).

    python3 -I select_threads.py next <dev|test> <curation_dir>   the (category, thread) pairs to judge next
"""
import collections
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python3 -I leaves the script's own folder off sys.path

from common import CATEGORIES, SPLIT_OF_MAILEX, load_jsonl, personas_of

RESERVES = 3
VERDICTS = {"eligible", "ineligible"}
REASONS = {"no_persona_role", "not_self_contained", "exceeds_seven_days", "no_category_evidence"}


def judgments(curation_dir, split):
    out = {}
    for j in load_jsonl(pathlib.Path(curation_dir) / "judgments.jsonl"):
        key = (j["category"], j["thread"])
        if j.get("split") != split or j["verdict"] not in VERDICTS or key in out:
            raise SystemExit(f"bad or repeated judgment: {j}")
        if j["verdict"] == "ineligible" and j.get("reason") not in REASONS:
            raise SystemExit(f"ineligible needs a reason from {sorted(REASONS)}: {j}")
        out[key] = j
    return out


def fill(cands, split, verdicts):
    """Returns (selection, needed). needed lists the next unjudged pairs that block the walk."""
    personas = personas_of(SPLIT_OF_MAILEX[split])
    used_threads, used_groups = set(), set()
    sel = {"rules": "RULES.md section 3", "split": split, "slots": [], "categories": {}, "complete": True}
    needed = []
    for cat in CATEGORIES:
        info = cands["categories"][cat]
        todo = list(personas)
        reserves, examined, exclusions = [], [], []
        for c in info["ranked"]:
            if not todo and len(reserves) >= RESERVES:
                break
            tid, gid = c["id"], c["group"]
            reason = ("quarantined" if c["quarantined"] else "thread_used" if tid in used_threads
                      else "group_used" if gid in used_groups else None)
            if reason:
                exclusions.append({"thread": tid, "reason": reason})
                continue
            j = verdicts.get((cat, tid))
            if j is None:
                needed.append({"category": cat, "thread": tid})
                sel["complete"] = False
                break
            examined.append(tid)
            if j["verdict"] == "ineligible":
                exclusions.append({"thread": tid, "reason": j["reason"]})
                continue
            if todo:
                persona = todo.pop(0)
                used_threads.add(tid)
                used_groups.add(gid)
                sel["slots"].append({"persona": persona, "category": cat, "thread": tid, "group": gid,
                                     "rank_key": c["rank_key"], "evidence_turns": j["evidence_turns"],
                                     "persona_role": j["persona_role"], "rationale": j["rationale"],
                                     "deadline": j.get("deadline"), "synthetic": False})
            elif gid not in {r["group"] for r in reserves}:
                reserves.append({"thread": tid, "group": gid, "rank_key": c["rank_key"]})
        verdict_counts = collections.Counter(verdicts[(cat, t)]["verdict"] for t in examined)
        sel["categories"][cat] = {
            "purpose": info["purpose"], "annotation_candidates": info["annotation_candidates"],
            "quarantined": info["quarantined"], "examined": len(examined),
            "eligible_among_examined": verdict_counts["eligible"],
            "ineligible_among_examined": verdict_counts["ineligible"],
            "exclusions": exclusions, "verified_reserves": reserves,
            "unfilled_personas": todo,
            "reserve_order_unexamined": [c["id"] for c in info["ranked"]
                                         if c["id"] not in examined and not c["quarantined"]
                                         and c["id"] not in {e["thread"] for e in exclusions}],
        }
        if todo and not needed:
            sel["categories"][cat]["shortfall"] = f"{len(personas) - len(todo)} of {len(personas)} slots qualified"
        if len(reserves) < RESERVES and not needed:
            sel["categories"][cat]["reserve_shortfall"] = f"{len(reserves)} of {RESERVES} reserves verified; candidates ran out"
        if needed:
            break
    return sel, needed


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "next":
        raise SystemExit(__doc__)
    import mailex
    split, cdir = sys.argv[2], sys.argv[3]
    threads = mailex.load()
    leak = mailex.leakage(threads)
    cands = mailex.candidates(threads, split, leak)
    sel, needed = fill(cands, split, judgments(cdir, split))
    if needed:
        n = needed[0]
        print(f"judge next: category={n['category']} thread={n['thread']}")
        print(f"read it with: python3 -I mailex.py show {split} {n['thread']}")
    else:
        print("all slots and reserves are decided")
        for s in sel["slots"]:
            print(f"  {s['persona']} {s['category']} {s['thread']}")
