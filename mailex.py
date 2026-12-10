"""MailEx threads: parsing, leakage checks and story groups (RULES.md section 4), and annotation candidates (section 3).

    python3 -I mailex.py show <dev|test> <stem>    prints one thread as a curator reads it
"""
import collections
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python3 -I leaves the script's own folder off sys.path

from common import CATEGORIES, HERE, rank_key, ranked
from sources import mailex_dir

SPLITS = ("train", "dev", "test")
SEPARATOR = re.compile(r"^-{29}\s*$")
HEADER = re.compile(r"^(FROM|TO|CC|BCC|SUBJECT|DATE|SENT)\s*:", re.I)
BOILERPLATE = (
    re.compile(r"This e-mail is the property of Enron Corp.*?Thank you\.", re.S),
    re.compile(r"^\s*-+\s*(Original Message|Forwarded by)[^\n]*$", re.M | re.I),
    re.compile(r"^\s*>[^\n]*$", re.M),
    re.compile(r"^\s*[*\-=_]{3,}\s*$", re.M),
    re.compile(r"Do You Yahoo!\?[^\n]*(\n[^\n]*yahoo\.com[^\n]*)?", re.I),
    re.compile(r"Get your FREE download of MSN Explorer at http://explorer\.msn\.com[^\n]*", re.I),
)
TOKEN = re.compile(r"[a-z0-9']+")
PASSAGE_WORDS = 20
SHINGLE_WORDS = 5
JACCARD_MIN = 0.80
REQUEST = {"Request_Action", "Request_Data", "Request_Action_Data", "Request_Meeting", "Request_Meeting_Data"}
DELIVER = {"Deliver_Action_Data", "Deliver_Data", "Deliver_Meeting_Data"}
AMEND = {"Amend_Data", "Amend_Meeting_Data", "Amend_Action_Data"}
NEGATIVE = "Deliver Confirmation : Negative"
# KClaw's reader bake-off fixtures are not published; set WEEK_BENCH_READER_CASES to that folder to compare against them.
READER_CASES = pathlib.Path(os.environ["WEEK_BENCH_READER_CASES"]) if os.environ.get("WEEK_BENCH_READER_CASES") else None


def load(cache=None):
    """{stem: {"split", "json", "raw_messages" (oldest first) or None}}."""
    root = mailex_dir(cache)
    raw_names = {f.rstrip("."): f for f in os.listdir(root / "raw_threads")}
    threads = {}
    for split in SPLITS:
        for f in sorted(os.listdir(root / split)):
            stem = f[:-5]
            raw = raw_names.get(stem)
            threads[stem] = {
                "split": split,
                "json": json.loads((root / split / f).read_text(encoding="utf-8")),
                "raw_messages": parse_raw((root / "raw_threads" / raw).read_text(encoding="utf-8", errors="replace")) if raw else None,
            }
            threads[stem]["aligned"] = alignment(threads[stem]) == "ok"
    return threads


def parse_raw(text):
    blocks, cur = [], []
    for line in text.splitlines():
        if SEPARATOR.match(line):
            blocks.append(cur)
            cur = []
        else:
            cur.append(line)
    blocks.append(cur)
    msgs = []
    for b in blocks:
        headers, body, in_head = {}, [], True
        for line in b:
            m = HEADER.match(line)
            if in_head and m:
                headers[m.group(1).upper()] = line[m.end():].strip()
                continue
            if in_head and not line.strip() and not headers:
                continue
            in_head = False
            body.append(line)
        if headers or any(l.strip() for l in body):
            msgs.append({"headers": headers, "body": "\n".join(body).strip()})
    return list(reversed(msgs))  # raw lists newest first; turns run oldest first


def tokens(text):
    for rx in BOILERPLATE:
        text = rx.sub(" ", text)
    return TOKEN.findall(text.lower())


def flat(turn):
    """A JSON turn is a token list, or (327 of 3,936 turns) a list of token lists."""
    return [w for x in turn for w in (x if isinstance(x, list) else [x])]


def turn_text(thread, i):
    if thread["aligned"]:
        return thread["raw_messages"][i]["body"]
    return " ".join(flat(thread["json"]["sentences"][i]))


def alignment(thread):
    """"ok" when the raw thread's messages, reversed, line up with the JSON turns. Compares letters and digits
    only, since the JSON is tokenized ("Did n't") and the raw text is not ("Didn't")."""
    raw, turns = thread["raw_messages"], thread["json"]["sentences"]
    if not raw:
        return "no_raw"
    if len(raw) != len(turns):
        return "count_differs"
    squash = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    for msg, turn in zip(raw, turns):
        head = squash(" ".join(flat(turn)))[:30]
        if head and head not in squash(msg["body"]):
            return "order_differs"
    return "ok"


class Groups:
    def __init__(self, ids):
        self.parent = {i: i for i in ids}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def ngrams(toks, n):
    return {" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def reader_fixture_texts():
    texts = []
    if READER_CASES is None:
        print("reader fixtures: not compared (WEEK_BENCH_READER_CASES is unset)", file=sys.stderr)
        return texts
    if not READER_CASES.is_dir():
        raise SystemExit(f"WEEK_BENCH_READER_CASES is not a folder: {READER_CASES}")

    def walk(v):
        if isinstance(v, str):
            if len(TOKEN.findall(v.lower())) >= SHINGLE_WORDS:
                texts.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for p in sorted(READER_CASES.glob("*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                walk(json.loads(line))
    tsv = READER_CASES / "CASES.tsv"
    if tsv.exists():
        for line in tsv.read_text(encoding="utf-8").splitlines():
            walk(line.split("\t"))
    return texts


def leakage(threads):
    """Story groups over all splits, flagged pairs, and the quarantine (RULES.md section 4)."""
    msgs = []  # (owner, tokens); owner is a thread stem or "reader:<n>"
    for stem in sorted(threads):
        t = threads[stem]
        for i in range(len(t["json"]["sentences"])):
            msgs.append((stem, tokens(turn_text(t, i))))
    fixtures = reader_fixture_texts()
    for n, text in enumerate(fixtures):
        msgs.append((f"reader:{n}", tokens(text)))
    groups = Groups([o for o, _ in msgs])
    passage_index, shingle_index = collections.defaultdict(set), collections.defaultdict(set)
    shingle_sets = []
    for k, (owner, toks) in enumerate(msgs):
        for g in ngrams(toks, PASSAGE_WORDS):
            passage_index[g].add(owner)
        s = ngrams(toks, SHINGLE_WORDS)
        shingle_sets.append(s)
        for g in s:
            shingle_index[g].add(k)
    flagged = {"passage": set(), "jaccard": set()}

    def flag(kind, a, b):
        groups.union(a, b)
        if not (a.startswith("reader:") and b.startswith("reader:")):  # fixture-to-fixture pairs are not leakage
            flagged[kind].add(tuple(sorted((a, b))))

    for owners in passage_index.values():
        if len(owners) > 1:
            first, *rest = sorted(owners)
            for o in rest:
                flag("passage", first, o)
    for k, s in enumerate(shingle_sets):
        if not s:
            continue
        shared = collections.Counter()
        for g in s:
            for j in shingle_index[g]:
                if j > k and msgs[j][0] != msgs[k][0]:
                    shared[j] += 1
        for j, c in shared.items():
            if c / (len(s) + len(shingle_sets[j]) - c) >= JACCARD_MIN:
                flag("jaccard", msgs[k][0], msgs[j][0])
    members = collections.defaultdict(set)
    for o, _ in msgs:
        members[groups.find(o)].add(o)
    group_of, quarantine = {}, {}
    for root, owners in members.items():
        stems = sorted(o for o in owners if not o.startswith("reader:"))
        if not stems:
            continue
        gid = f"g-{stems[0]}"
        splits = {threads[s]["split"] for s in stems}
        for s in stems:
            group_of[s] = gid
        if {"dev", "test"} <= splits:
            for s in stems:
                quarantine[s] = "cross_split_story_group"
        if any(o.startswith("reader:") for o in owners):
            for s in stems:
                quarantine.setdefault(s, "collides_with_reader_fixture")
    sizes = collections.Counter(len([o for o in m if not o.startswith("reader:")]) for m in members.values())
    return {
        "rules": "RULES.md section 4",
        "message_ids": "unavailable: MailEx raw threads carry no Message-ID header",
        "boilerplate_patterns": [rx.pattern for rx in BOILERPLATE],
        "messages_compared": len(msgs), "reader_fixture_texts": len(fixtures),
        "flagged_pairs": {k: len(v) for k, v in flagged.items()},
        "flagged_pair_list": {k: [list(p) for p in sorted(v)] for k, v in flagged.items()},
        "group_size_histogram": {str(k): v for k, v in sorted(sizes.items())},
        "multi_thread_groups": sum(1 for m in members.values() if len([o for o in m if not o.startswith("reader:")]) > 1),
        "quarantine": dict(sorted(quarantine.items())),
        "quarantine_counts": dict(collections.Counter(quarantine.values())),
        "group_of": dict(sorted(group_of.items())),
    }


NOT_A_NAME = {"mailto", "com", "net", "org", "www", "http", "https", "the", "and", "for"}


def identifiers(thread):
    """Emails and name words from the thread's FROM, TO and CC headers; the persona lint bans them."""
    out = set()
    for msg in thread["raw_messages"] or []:
        for k in ("FROM", "TO", "CC", "BCC"):
            v = msg["headers"].get(k, "")
            out.update(re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", v))
            out.update(w for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", re.sub(r"\S+@\S+", " ", v))
                       if w.lower() not in NOT_A_NAME)
    return sorted(out)


def events_by_turn(thread):
    out = []
    for i in range(len(thread["json"]["sentences"])):
        evs = thread["json"]["events"].get(f"turn_{i}", {})
        out.append({et: v for et, v in evs.items() if et != "O"})
    return out


def categories_of(thread):
    turns = events_by_turn(thread)
    has = lambda i, kinds: any(et in kinds for et in turns[i])
    negative = lambda i: any(NEGATIVE in x for et in turns[i] if et in DELIVER for x in turns[i][et].get("extras", []))
    n = len(turns)
    cats = set()
    if any(has(i, REQUEST) and any(has(j, DELIVER) for j in range(i + 1, n)) for i in range(n)):
        cats.add("completed")
    if any(has(j, AMEND) or negative(j) for j in range(1, n)):
        cats.add("changed")
    if any(has(i, REQUEST) and not any(has(j, DELIVER) for j in range(i + 1, n)) for i in range(n)):
        cats.add("outstanding")
    if any(has(i, REQUEST | AMEND | {"Deliver_Action_Data"}) for i in range(n)):
        cats.add("quiet")
    return cats


def candidates(threads, split, leak):
    out = {"rules": "RULES.md section 3", "split": split, "threads_in_split": 0, "categories": {}}
    stems = [s for s, t in threads.items() if t["split"] == split]
    out["threads_in_split"] = len(stems)
    out["alignment"] = dict(collections.Counter(alignment(threads[s]) for s in stems))
    cats = {s: categories_of(threads[s]) for s in stems}
    for c in CATEGORIES:
        purpose = f"mailex.{split}.{c}"
        ids = ranked(purpose, [s for s in stems if c in cats[s]])
        out["categories"][c] = {
            "purpose": purpose,
            "annotation_candidates": len(ids),
            "quarantined": sum(1 for s in ids if s in leak["quarantine"]),
            "ranked": [{"id": s, "rank_key": rank_key(purpose, s), "group": leak["group_of"][s],
                        "quarantined": leak["quarantine"].get(s)} for s in ids],
        }
    return out


def show(thread):
    lines = []
    for i, ev in enumerate(events_by_turn(thread)):
        h = thread["raw_messages"][i]["headers"] if thread["aligned"] else {}
        lines.append(f"=== turn {i}  FROM: {h.get('FROM', '?')}  TO: {h.get('TO', '?')}  CC: {h.get('CC', '')}  "
                     f"SUBJECT: {h.get('SUBJECT', '?')}  DATE: {h.get('DATE', '')}")
        lines.append(turn_text(thread, i))
        for et, v in sorted(ev.items()):
            trig = "; ".join(str(x) for x in v.get("triggers", []))[:300]
            lines.append(f"  [annotation] {et}: {trig}  {sorted(set(v.get('extras', [])) - {''})}")
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "show":
        th = load()
        t = th[sys.argv[3]]
        if t["split"] != sys.argv[2]:
            raise SystemExit(f"{sys.argv[3]} is in {t['split']}, not {sys.argv[2]}")
        print(show(t))
    else:
        raise SystemExit(__doc__)
