"""Frozen constants and the few helpers every step shares. RULES.md is the prose owner of these values."""
import hashlib
import json
import os
import pathlib
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SOURCES = json.loads((HERE / "sources.json").read_text())
SEED = SOURCES["seed"]
VERSION = SOURCES["dataset_version"]
CATEGORIES = ("completed", "changed", "outstanding", "quiet")
PERSONAS = {
    "val-a": {"split": "validation", "mailex_split": "dev", "template": "SimpleCalendarAddOneEvent"},
    "val-b": {"split": "validation", "mailex_split": "dev", "template": "SimpleCalendarAddOneEventTomorrow"},
    "test-a": {"split": "test", "mailex_split": "test", "template": "SimpleCalendarAddOneEventRelativeDay"},
    "test-b": {"split": "test", "mailex_split": "test", "template": "SimpleCalendarDeleteOneEvent"},
}
SPLIT_OF_MAILEX = {"dev": "validation", "test": "test"}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def personas_of(split):
    return [p for p, v in PERSONAS.items() if v["split"] == split]


def rank_key(purpose, sid):
    return hashlib.sha256(f"{SEED}|{purpose}|{sid}".encode("utf-8")).hexdigest()


def ranked(purpose, ids):
    return sorted((str(i) for i in ids), key=lambda i: (rank_key(purpose, i), i))


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, indent=1, ensure_ascii=False) + "\n"


def dump(path, obj):
    """Write canonical JSON atomically, so a crashed run never leaves a half file a rerun would trust."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(canonical(obj))
    os.replace(tmp, path)


def load(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def load_jsonl(path):
    path = pathlib.Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def default_cache():
    return pathlib.Path(os.environ.get("WEEK_BENCH_CACHE", pathlib.Path.home() / ".cache" / "kclaw-week-bench"))
