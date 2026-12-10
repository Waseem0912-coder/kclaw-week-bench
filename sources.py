"""Fetch the pinned source files into the cache, refuse any whose hash differs, and parse them."""
import csv
import gzip
import pathlib
import shutil
import tempfile
import urllib.request
import zipfile

from common import SOURCES, default_cache, sha256_file

MAILEX = SOURCES["sources"]["mailex"]
AMI = SOURCES["sources"]["ami2019"]


def _fetch(url, dest, sha):
    dest = pathlib.Path(dest)
    if dest.exists() and sha256_file(dest) == sha:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    got = sha256_file(tmp)
    if got != sha:
        tmp.unlink()
        raise SystemExit(f"hash mismatch for {url}: got {got}, pinned {sha}")
    tmp.replace(dest)
    return dest


def fetch(cache=None):
    """Idempotent: a verified file is kept, a missing or wrong one is fetched again."""
    cache = pathlib.Path(cache or default_cache())
    archive = _fetch(MAILEX["archive_url"], cache / MAILEX["archive_file"], MAILEX["archive_sha256"])
    extracted = cache / "mailex"
    if not (extracted / "data" / "dev").is_dir():
        tmp = pathlib.Path(tempfile.mkdtemp(dir=cache, prefix=".mailex."))
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        if extracted.exists():
            shutil.rmtree(extracted)
        tmp.replace(extracted)
    _fetch(AMI["file_url"], cache / AMI["file"], AMI["file_sha256"])
    return cache


def mailex_dir(cache=None):
    return pathlib.Path(cache or default_cache()) / "mailex" / "data"


def ami_rows(cache=None):
    path = pathlib.Path(cache or default_cache()) / AMI["file"]
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f, delimiter=";")


if __name__ == "__main__":
    print(fetch())
