# Week benchmark (kclaw-week-v1)

A regression benchmark for Eevee. Four invented people each live through a Monday to Sunday week, replayed on one
real Android test phone, one persona at a time. `val-a` and `val-b` are for validation and tuning. `test-a` and
`test-b` are held out and sealed. The benchmark asks four questions:

1. Did Eevee notice the right request?
2. Did it update its understanding when the situation changed?
3. Did it stay quiet when it should?
4. Did it do the phone action exactly once?

This is a regression benchmark of deliberately selected cases. Its rates are not production failure rates, which
need a separate representative sample.

This repository is the benchmark exported on its own from the KClaw repository (source commit `5cbb623d36`). Every
command here runs from this folder with Python 3 and its standard library only. The replay needs `adb`, a KClaw
`dogfoodUser` APK and the reference phone (`RUNBOOK.md`). The held-out test split is not here and never will be:
only its counts and digests are, in `manifests/sealed-test.json` and `manifests/overlap-audit.json`.

## What a week is made of

| Part | Source | Per persona |
|---|---|---|
| Four email stories: a completed request, a changed plan, an outstanding request, a quiet look-alike | MailEx (EMNLP 2023), dev split for validation and test split for test, adapted to invented people | 4 threads |
| Background notification timing, one 2-hour window per day | AmI 2019 notification logs, one donor per persona, invented payloads | 7 windows |
| One phone action, checked AndroidWorld-style on the calendar provider | AndroidWorld calendar task templates, distinct across splits | 1 action, 3 checks |
| A chat request, a process restart and one overnight segment at real speed | authored, labelled `kclaw-authored`, linked to a parent story | 4 events |

## Files

| File | Owns |
|---|---|
| `RULES.md` | the frozen selection, leakage and scoring rules (committed before any selection ran) |
| `sources.json` | pinned source revisions, download URLs, file hashes and licenses |
| `CURATION.md` | the procedure a curator follows for one split |
| `build.py` | the whole build: fetch, AmI windows, MailEx leakage and candidates, slot filling, assembly, audit, digests |
| `ami.py`, `mailex.py`, `select_threads.py`, `assemble.py`, `audit.py` | one step each |
| `replay.py` | drives the phone (`run`) or prints every command it would send (`plan`) |
| `score.py` | scores runs, and `--self-test` shows wrong outcomes being caught |
| `RUNBOOK.md` | the real-device procedure |
| `BASELINE.md` | what has been measured and what is pending |
| `curation/dev/` | validation verdicts, persona files and story files (build inputs) |
| `dataset/validation/<persona>/` | `week.json` (replay input, never an answer) and `expected.json` (checkpoints) |
| `manifests/` | eligibility counts, selections, exclusions, reserves, leakage groups, AmI registry, overlap audit, digests |

## Commands

Run from this folder. Sources download once to `~/.cache/kclaw-week-bench` (override with `WEEK_BENCH_CACHE`) and
are refused if a hash differs from `sources.json`.

The MailEx leakage check also compared every thread against KClaw's reader bake-off fixtures (4,907 texts), which
are not published. The committed `manifests/mailex-leakage.json` records that comparison. Set
`WEEK_BENCH_READER_CASES` to that fixtures folder to repeat it. Without it, the build prints that the fixtures were
not compared and produces the same validation files and digest, and `mailex-leakage.json` changes only in its
counts (`reader_fixture_texts` 0, `messages_compared` 3,936, no fixture-only groups).

```bash
python3 -I build.py --split validation --curation curation/dev
python3 -I build.py --split validation --curation curation/dev --check-determinism
python3 -I score.py --self-test --expected dataset/validation/val-a/expected.json --expected dataset/validation/val-b/expected.json
python3 -I audit.py
python3 -I replay.py plan --week dataset/validation/val-a/week.json --expected dataset/validation/val-a/expected.json
```

The test split builds only in a separate curation or evaluation context, into a sealed folder outside the repository:

```bash
python3 -I build.py --split test --curation <sealed>/curation --sealed-dir <sealed>
```

That build runs the cross-split overlap audit and its self-test, and writes `manifests/overlap-audit.json` and
`manifests/sealed-test.json` (digests and coverage counts only) into this folder.

## Data sources and licenses

| Source | Used for | License |
|---|---|---|
| [MailEx](https://github.com/salokr/Email-Event-Extraction) (Srivastava et al., EMNLP 2023) | email stories, adapted to invented people | CC BY-SA 4.0 |
| [AmI 2019 notifications](https://github.com/komis1/ami2019-notifications) (Komninos et al., AmI 2019) | notification timing, package category and device state only; no row copied | README: free to use for any purpose, cite the paper; LICENSE file: GPL-3.0 |
| [AndroidWorld](https://github.com/google-research/android_world) | calendar task templates and the add/remove checks, reimplemented in `score.py` | Apache-2.0 |

The code and documents are under the MIT License (`LICENSE`). Files holding text derived from MailEx (everything
under `dataset/`, `curation/` and `manifests/`) are not: they are shared under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), the license of the MailEx data. Pinned revisions and
file hashes are in `sources.json`.
