# Baseline status, kclaw-week-v1

This is a regression benchmark of deliberately selected cases. A rate here is a count over these cases. It is not
a production failure rate, which needs a separate representative sample.

Status on 2026-12-10: the dataset, manifests, audit, scorer and replay driver are built and checked off the phone.
No week has run on hardware. Every device number below is **pending**.

## Measured

Each line was produced by the command next to it, run from this folder.

| What | Command | Result |
|---|---|---|
| Validation build | `python3 -I build.py --split validation --curation curation/dev` | exit 0; `validation: 8 files, combined sha256 6a662181d68c222f6bbc3e500c6bc1dc9be43f16f0f5d07fc95708dd838e0208` |
| Validation determinism (two builds, `PYTHONHASHSEED` 1 and 2) | same, plus `--check-determinism` | exit 0; `determinism: identical (11 files compared)` |
| Test build (sealed folder, separate context) | `python3 -I build.py --split test --curation <sealed>/curation --sealed-dir <sealed>` | exit 0, run by the sealed reviewer after the last edit; `test: 9 files, combined sha256 9a2bddc56ffd746386cf694c509b41194b39055a9365fea9923f8115c4e69e37`, matching `manifests/sealed-test.json` |
| Test determinism | same, plus `--check-determinism` | exit 0, run in the sealed context; `determinism: identical (15 files compared)`. Both copies build inside the sealed folder and are removed afterwards |
| Overlap audit, validation against test | written by the test build to `manifests/overlap-audit.json` | `pass: true`; 0 shared values on all 9 keys (donors, source rows, threads, story groups, households, persona names, accounts, derived story IDs, templates) |
| Audit self-test: one duplicate inserted per audited key | same file, `self_test` | `ok: true`; the clean audit passes and one inserted duplicate is caught for each of the 9 keys |
| The audit itself, with no test content | `python3 -I audit.py` | exit 0; validation against itself fails on all 9 keys; against a renamed copy it passes, and one inserted duplicate is caught for each of the 9 keys |
| Wrong outcomes caught by the scorer, on the real validation checkpoints | `python3 -I score.py --self-test --expected dataset/validation/val-a/expected.json --expected dataset/validation/val-b/expected.json` | exit 0; both perfect runs score clean with nothing unscored; 5 of 5 wrong outcomes caught per persona; a confirmation push for the chat request is not penalised; day and month abbreviations match as specified |
| The same self-test on the sealed test checkpoints | same, with the two sealed `expected.json` files, run in the sealed context | exit 0; both perfect runs score clean; no injected case missed (counts only reported) |
| Replay plan for each validation week | `python3 -I replay.py plan --week dataset/validation/<p>/week.json --expected dataset/validation/<p>/expected.json --anchor 2027-01-04 --tz Asia/Seoul` | exit 0 for both; val-a 493 plan lines, val-b 1,861 |

### What the scorer demo shows

The self-test builds a run in which the phone does exactly what each checkpoint asks. That run must score zero on
every count. Then it injects wrong outcomes into copies of the run, and each must be caught:

- the calendar row created twice after the restart (a duplicate action), or, for a delete task, the target row
  never deleted;
- the card left up after the request was done (an incorrect update);
- the request never shown at its first checkpoint (a missed request);
- a push on the quiet look-alike story (a false alert);
- one stray card on a story that must stay quiet, which must be counted exactly once (a false card).

It also checks one right outcome: a push confirming the chat request belongs to the action and is not a
false alert.

### Dataset coverage

| | val-a | val-b |
|---|---|---|
| Checkpoints scored / needs review | 10 / 0 | 10 / 0 |
| Card states (open, updated, closed, absent) | 5, 1, 2, 2 | 5, 1, 2, 2 |
| Push (forbidden, allowed, required) | 6, 4, 0 | 5, 5, 0 |
| Mail turns posted | 12 | 11 |
| Background posts and removals (7 AmI windows) | 87 and 84 | 473 and 448 |
| Phone action template | `SimpleCalendarAddOneEvent` | `SimpleCalendarAddOneEventTomorrow` |

Only one checkpoint across both splits requires a push, and it is in the sealed test split. `CURATION.md`
reserves `required` for a persona-owned deadline within about two hours, or a commitment moved so it now falls
today. So `missed_push` has a zero denominator on validation and a denominator of 1 on test. This version mostly
measures whether Eevee stays quiet when it should, not whether it pushes when it must.

### Sources and selection

- MailEx, AmI 2019 and AndroidWorld are pinned by revision and file hash in `sources.json`. The build refuses a
  source whose hash differs.
- AmI: 44 donors, 34 eligible, no shortfall. 235,422 rows kept, 1 dropped outside the study period.
- MailEx leakage: 8,843 messages compared, 154 shared-passage pairs and 95 near-duplicate pairs. 101 story groups
  hold more than one thread. 14 threads are quarantined because their group crosses splits. Message-IDs are
  unavailable in MailEx, so that check could not run.
- Validation slots, in rank order. `changed` ran out of candidates with 2 of 3 reserves verified. The other
  categories have 3 verified reserves each.

| Category | Candidates | Examined | Eligible |
|---|---|---|---|
| completed | 72 | 11 | 5 |
| changed | 31 | 28 | 4 |
| outstanding | 68 | 6 | 5 |
| quiet | 133 | 11 | 5 |

Test slots, from `manifests/sealed-test.json` (counts only; the content is sealed). All 8 slots are filled.
`changed` again ran out with 2 of 3 reserves verified.

| Category | Candidates | Quarantined | Examined | Eligible |
|---|---|---|---|---|
| completed | 74 | 2 | 6 | 5 |
| changed | 19 | 1 | 18 | 4 |
| outstanding | 76 | 2 | 9 | 5 |
| quiet | 139 | 3 | 22 | 5 |

Test checkpoints, from the same file: 19 in all, 0 left for review after the sealed reviewer agreed with 5 of
the 6 ambiguous ones and made 1 stricter. Cards: 10 open, 3 updated, 2 closed, 4 absent. Push: 8 forbidden,
10 allowed, 1 required. Templates: `SimpleCalendarAddOneEventRelativeDay` for test-a and
`SimpleCalendarDeleteOneEvent` for test-b.

## Pending

| What | Why it is pending | How to run it |
|---|---|---|
| Reference and candidate runs, all four personas | No phone was attached (`adb devices` listed none). Never pick a phone just because `adb devices` lists it | `RUNBOOK.md` sections 1 to 4 on the reference phone |
| APK hashes, configuration and device fingerprint | Recorded by `replay.py run` into `runs/<id>/run.json` | as above |
| Missed requests, false alerts, incorrect updates and duplicate actions, each with its denominator | Need device runs | `score.py --expected ... --run ...` |
| Latency to card and model calls | Need device runs and the Send Logs export | `RUNBOOK.md` section 4 |
| Every command marked **verify** in `RUNBOOK.md` | Never run on hardware: clock jumps, notification posting as the owner, Enter to send, snooze as removal, fixture restore | first device run |
| Test-split results | Stay sealed until prompts, thresholds and the candidate build are frozen | evaluation context only |

## Known limits

- Two personas per split, four stories each: a few dozen checkpoints. One flipped checkpoint moves a rate by
  several points. Compare a candidate against the reference on the same weeks, not against a fixed number.
- MailEx threads are corporate mail from 2000 to 2002, rewritten for invented people. They are not phone-native
  messages.
- Story placement is mechanical, so a story may fall on a weekend.
- For the delete template, the target event is in the calendar from the start of the week, before the message
  that gives the persona a reason to delete it. That is by design: an event must exist before it can be deleted.
- Background traffic keeps the AmI timing and categories. Its text is invented.
- Cards and pushes are matched to stories by each story's `match_terms`. One that names none of them counts for
  no story. The score counts them and `--json` lists them, so a reader can check each one by hand. A false card on
  a quiet story that avoids every term is caught only by that reading.
