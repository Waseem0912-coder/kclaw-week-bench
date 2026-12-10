"""Build one split of the week benchmark from pinned sources, frozen rules and curation files.

    python3 -I build.py --split validation --curation curation/dev
    python3 -I build.py --split test --curation <sealed>/curation --sealed-dir <sealed>
    add --check-determinism to build twice in fresh processes and compare every byte

Validation writes into this folder. Test writes into the sealed folder, and only digests, coverage counts and the
overlap audit's verdict reach this folder.
"""
import argparse
import collections
import os
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python3 -I leaves the script's own folder off sys.path

import ami
import assemble
import audit
import mailex
import select_threads
import sources
from common import HERE, VERSION, canonical, load, personas_of, sha256_bytes

MAILEX_SPLIT = {"validation": "dev", "test": "test"}


def build(split, curation, cache):
    """Returns (outputs, public, needed): {relative path: object} for the split's root and for the repository."""
    sources.fetch(cache)
    curation = pathlib.Path(curation)
    mx = MAILEX_SPLIT[split]
    ami_m = ami.select(cache)
    threads = mailex.load(cache)
    leak = mailex.leakage(threads)
    cands = mailex.candidates(threads, mx, leak)
    sel, needed = select_threads.fill(cands, mx, select_threads.judgments(curation, mx))
    mine = {p: ami_m["personas"][p] for p in personas_of(split)}
    public = {
        "manifests/ami-registry.json": {k: v for k, v in ami_m.items() if k != "personas"},
        "manifests/mailex-leakage.json": leak,
    }
    outputs = {
        f"manifests/ami-{split}.json": {"rules": ami_m["rules"], "personas": mine},
        f"manifests/mailex-candidates-{mx}.json": cands,
        f"manifests/selection-{split}.json": sel,
    }
    if needed:
        return outputs, public, needed
    weeks, expecteds = {}, {}
    for persona in personas_of(split):
        pdoc = load(curation / "personas" / f"{persona}.json")
        slots = [s for s in sel["slots"] if s["persona"] == persona]
        docs = {s["category"]: load(curation / "stories" / f"{persona}-{s['category']}.json") for s in slots}
        people = {s["thread"]: mailex.identifiers(threads[s["thread"]]) for s in slots}
        turns = {s["thread"]: len(threads[s["thread"]]["json"]["sentences"]) for s in slots}
        week, exp = assemble.persona_week(persona, pdoc, slots, docs, people, turns, mine[persona])
        weeks[persona], expecteds[persona] = week, exp
        outputs[f"dataset/{split}/{persona}/week.json"] = week
        outputs[f"dataset/{split}/{persona}/expected.json"] = exp
    f = audit.facts(split, mine, sel["slots"], weeks, expecteds, ami_m["donor_split_assignment"])
    outputs[f"manifests/facts-{split}.json"] = f
    if split == "test":
        val = load(HERE / "manifests" / "facts-validation.json")
        result = audit.audit(val, f)
        outputs["manifests/overlap-audit.json"] = result
        public["manifests/overlap-audit.json"] = {**audit.public(result), "self_test": audit.self_test(val, f)}
        public["manifests/sealed-test.json"] = coverage(sel, mine, expecteds)
    return outputs, public, []


def coverage(sel, ami_personas, expecteds):
    """What the tuning side may see about the test split: counts only."""
    cats = {c: {k: v for k, v in info.items() if k in ("annotation_candidates", "quarantined", "examined",
                                                      "eligible_among_examined", "ineligible_among_examined", "shortfall")}
            | {"verified_reserves": len(info["verified_reserves"]), "unfilled_slots": len(info["unfilled_personas"])}
            for c, info in sel["categories"].items()}
    windows = {p: [{"weekday": d["weekday"], "rule": d["rule"], **d["stats"]} for d in a["days"]]
               for p, a in sorted(ami_personas.items())}
    cps = [cp for e in expecteds.values() for s in e["stories"] for cp in s["checkpoints"]]
    return {"categories": cats, "windows": windows, "checkpoints": len(cps),
            "needs_review": sum(cp["review"] == "needs_review" for cp in cps),
            "card": dict(sorted(collections.Counter(cp["card"] for cp in cps).items())),
            "push": dict(sorted(collections.Counter(cp["push"] for cp in cps).items()))}


def write(root, files):
    blobs = {}
    for rel, obj in sorted(files.items()):
        data = canonical(obj).encode("utf-8")
        path = pathlib.Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        blobs[rel] = sha256_bytes(data)
    return blobs


def run(args):
    if (args.split == "test") != bool(args.sealed_dir):
        raise SystemExit("--sealed-dir is required for test and refused for validation")
    out_root = pathlib.Path(args.out_root or args.sealed_dir or HERE)
    public_root = pathlib.Path(args.public_root or HERE)
    try:
        outputs, public, needed = build(args.split, args.curation, args.cache)
    except assemble.Lint as e:
        raise SystemExit(f"lint: {e}")
    digests = write(out_root, outputs)
    write(public_root, public)
    if needed:
        n = needed[0]
        print(f"curation incomplete: judge category={n['category']} thread={n['thread']}")
        return 3
    combined = sha256_bytes("".join(f"{k} {v}\n" for k, v in sorted(digests.items())).encode())
    digest_doc = {"version": VERSION, "split": args.split, "files": digests, "combined": combined}
    write(out_root, {f"manifests/digest-{args.split}.json": digest_doc})
    if args.split == "test":
        sealed = load(public_root / "manifests/sealed-test.json")
        write(public_root, {"manifests/sealed-test.json": {**sealed, "digest": digest_doc}})
        verdict = load(public_root / "manifests/overlap-audit.json")
        print(f"overlap audit: {'PASS' if verdict['pass'] else 'FAIL'}; self-test {'ok' if verdict['self_test']['ok'] else 'FAILED'}")
        if not verdict["pass"] or not verdict["self_test"]["ok"]:
            return 4
    print(f"{args.split}: {len(digests)} files, combined sha256 {combined}")
    return 0


def check_determinism(args):
    """Two builds in fresh processes with different hash seeds; every output byte must match. A test build holds
    sealed content, so it runs inside the sealed folder; both builds are removed afterwards."""
    trees = []
    scratch = pathlib.Path(args.sealed_dir) / "scratch" if args.sealed_dir else None
    if scratch:
        scratch.mkdir(parents=True, exist_ok=True)
    for seed in ("1", "2"):
        with tempfile.TemporaryDirectory(prefix="week-bench-det-", dir=scratch) as tmp_dir:
            trees.append(_build_tree(args, pathlib.Path(tmp_dir), seed))
    same = trees[0] == trees[1]
    diff = sorted(k for k in set(trees[0]) | set(trees[1]) if trees[0].get(k) != trees[1].get(k))
    print(f"determinism: {'identical' if same else 'DIFFERENT'} ({len(trees[0])} files compared)")
    for k in diff:
        print(f"  differs: {k}")
    return 0 if same else 5


def _build_tree(args, tmp, seed):
    cmd = [sys.executable, "-I", str(HERE / "build.py"), "--split", args.split, "--curation", str(args.curation),
           "--out-root", str(tmp / "out"), "--public-root", str(tmp / "public")]
    if args.sealed_dir:
        cmd += ["--sealed-dir", str(args.sealed_dir)]
    if args.cache:
        cmd += ["--cache", str(args.cache)]
    env = {**os.environ, "PYTHONHASHSEED": seed}
    if args.split == "test":  # the test build reads the validation facts from the public root
        (tmp / "public" / "manifests").mkdir(parents=True)
        (tmp / "public" / "manifests" / "facts-validation.json").write_bytes(
            (HERE / "manifests" / "facts-validation.json").read_bytes())
    subprocess.run(cmd, check=True, env=env, stdout=subprocess.DEVNULL)
    return {str(p.relative_to(tmp)): p.read_bytes() for p in sorted(tmp.rglob("*")) if p.is_file()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=("validation", "test"), required=True)
    ap.add_argument("--curation", required=True)
    ap.add_argument("--sealed-dir")
    ap.add_argument("--cache")
    ap.add_argument("--out-root", help=argparse.SUPPRESS)
    ap.add_argument("--public-root", help=argparse.SUPPRESS)
    ap.add_argument("--check-determinism", action="store_true")
    a = ap.parse_args()
    sys.exit(check_determinism(a) if a.check_determinism else run(a))
