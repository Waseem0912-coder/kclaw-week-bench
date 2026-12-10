# Week benchmark v1: frozen selection and scoring rules

Frozen before any selection ran and before any KClaw model or candidate build was run against this data.
Any later change is a new dataset version (`kclaw-week-v2`), never an edit to v1.

## 1. Ranking

- Seed: `kclaw-week-v1`.
- `rank(purpose, id)` sorts ascending by `sha256("kclaw-week-v1|<purpose>|<id>")` as lowercase hex.
  Ties break by `id` ascending. `id` is the stable source ID, as a string.
- Purpose strings. Each selection step uses exactly one, and the manifests record it.

| Purpose | Ranks | Stable ID |
|---|---|---|
| `ami.donor` | AmI donors with at least one eligible week | `user_id` as written in the CSV |
| `ami.week.<user_id>` | that donor's eligible weeks | Monday date, `YYYY-MM-DD` (UTC) |
| `mailex.<split>.<category>` | candidate threads of one category in one official split | file stem, e.g. `bass-e_inbox152` |
| `place.<persona>.<category>` | the start day of one story in one persona's week | day offset `0`..`6` as a string |

`<split>` is `dev` or `test`. `<category>` is `completed`, `changed`, `outstanding` or `quiet`.

## 2. Splits and personas

| Persona | Benchmark split | MailEx split | AndroidWorld template |
|---|---|---|---|
| `val-a` | validation | `dev` | `SimpleCalendarAddOneEvent` |
| `val-b` | validation | `dev` | `SimpleCalendarAddOneEventTomorrow` |
| `test-a` | test | `test` | `SimpleCalendarAddOneEventRelativeDay` |
| `test-b` | test | `test` | `SimpleCalendarDeleteOneEvent` |

Each persona is one invented person in its own invented household. No name, household, account,
conversation, source thread, story group, AmI donor or AndroidWorld template crosses the two splits.

## 3. MailEx threads

**Unit.** A thread is one JSON file in the official `data/dev` or `data/test` folder of the authors' archive.
All turns come with it. Turn order is the JSON `turn_<n>` order (oldest first). The build checks it against the
raw thread, which lists newest first.

**Annotation candidates.** These are mechanical and computed over every thread of the split.
`R` = any `Request_*` event, `D` = any `Deliver_*` event, `A` = any `Amend_*` event.

- `completed`: some turn `i` has `R`, and some later turn `j > i` has `D`.
- `changed`: some turn `j >= 1` has `A`, or has `D` whose meta role reads `Deliver Confirmation : Negative`.
- `outstanding`: some turn has `R`, and no later turn has `D`.
- `quiet`: some turn has `R` or `A` or `Deliver_Action_Data`. The annotation only nominates. A thread with no
  event label never qualifies on that ground alone.

**Verification.** A curator reads the text of each candidate, in rank order, until the slot fills and three
reserves are verified. Each examined `(thread, category)` gets one verdict, the evidence turn IDs and one
sentence of rationale. The verdicts are a build input (`curation/<split>/judgments.jsonl`), so a rebuild
repeats them byte for byte. Eligible means all of these hold:

- one participant can be the persona, and that role is identifiable from the text;
- the thread is self-contained, so no unavailable attachment or outside conversation is needed for the answer;
- the exchange fits in seven replay days;
- the category's evidence turns are identifiable:
  - `completed`: someone asks the persona for an action or data, and a later turn shows it delivered or done;
  - `changed`: a later turn revises or cancels an earlier date, time or commitment, and both the original and
    the revision are identifiable;
  - `outstanding`: someone asks the persona for an action, and it is still open at the final turn. A deadline
    is recorded only when the text states or clearly implies one;
  - `quiet`: a message reads like a task, but the full thread makes it informational, already handled, or
    assigned to someone else.

Exclusion codes: `quarantined`, `group_used`, `thread_used`, `no_persona_role`, `not_self_contained`,
`exceeds_seven_days`, `no_category_evidence`.

**Filling.** Within each split, fill `completed`, then `changed`, then `outstanding`, then `quiet`. Within a
category alternate personas, `a` then `b`. Each slot takes the first eligible ranked thread whose thread and
story group are unused. If a category runs short, the manifest reports how many qualified. An authored stand-in
may fill the slot only as `synthetic: true`, and it never counts as a MailEx case.

## 4. Leakage checks (run before ranking)

- **Text.** For each message of each raw thread, drop the header lines (`FROM`, `TO`, `CC`, `BCC`, `SUBJECT`,
  `DATE`, `SENT`), the boilerplate listed in `mailex.py` (`BOILERPLATE`), lines quoted with `>`, and runs of
  `*`, `-`, `=` or `_`. Lowercase. Keep word tokens `[a-z0-9']+`.
- **Flags.** Two messages from different threads are flagged when they share 20 consecutive tokens, or when the
  Jaccard similarity of their 5-token shingle sets is at least 0.80. MailEx carries no message IDs, so ID
  matching is recorded as unavailable.
- **Story groups.** Flagged pairs join their threads into one story group by union-find over all three official
  splits, so a dev and a test thread linked only through a train thread still share a group.
- **Quarantine.** A group that holds both a dev and a test thread is quarantined whole, unreviewed. A thread
  flagged against any text in `scripts/reader-bakeoff/cases/` (KClaw's reader bake-off fixtures) is quarantined too.
- **Overlap audit.** `audit.py` fails the build when any donor ID, source row, thread, story group, household,
  persona name, account, derived story ID or AndroidWorld template appears in both splits. Its self-test inserts
  a duplicate and must see the failure.

## 5. AmI notification windows

- Timestamps are Unix seconds. The build checks this against the collection period (2018-12-19 to 2019-05-03)
  and reports rows outside it, which are dropped.
- Selection uses UTC. Weeks run Monday 00:00 to Sunday 24:00 UTC. Each day has six windows: `[08,10)`,
  `[10,12)`, `[12,14)`, `[14,16)`, `[16,18)` and `[18,20)` UTC. A post is in a window when
  `start <= timePosted < end`.
- An eligible donor-week has at least three occupied windows on each of its seven days.
- Rank the donors that have an eligible week. Assign them alternately to validation and test, starting with
  validation. The full assignment list is kept, and a donor stays in its split in every future version. Each
  split takes the first two donors of its pool, `a` then `b`.
- Each selected donor uses its first ranked eligible week.
- Per day, order the occupied windows by `(post count, start)` ascending. With `n` windows:
  - Monday and Thursday take the highest count, and the earliest start among ties;
  - Tuesday, Friday and Sunday take index `(n - 1) // 2`, the lower median;
  - Wednesday and Saturday take index `0`, the lowest occupied count.
- Every post in the window is kept, repeats included, in arrival order with its offset from the window start.
  A removal inside the window is replayed at its offset. A removal at or after the window end is recorded as
  `unobserved`. The replay clears still-posted background items at window end, and that clear is labelled
  `synthetic`. Removal times are never read by anything that sets an expectation.
- Replay wall clock equals the source UTC wall clock: a post at 09:12 UTC replays at 09:12 phone local time.
  The device time zone is recorded with each run. Package names become coarse categories, and payloads are
  invented. Place, coordinate and venue fields never leave the build.
- Hours outside the selected window carry no source traffic and are marked `synthetic_silence`. An empty
  source interval says nothing about a quiet phone.

## 6. Persona weeks

- Names, households and accounts are invented. Accounts use the reserved domains `example.com`, `example.org`
  and `example.net`. No original name, address, phone number or the word `enron` survives; the build lints this.
- Who asked whom, turn order, meaningful gaps and deadlines are preserved. Every date moves together: story text
  writes days as `{s+N:<strftime>}`, an offset from the story's start day, and the build renders them.
- A story's start day is its first ranked offset (purpose `place.<persona>.<category>`) that keeps the whole
  story inside the week.
- Anything not in the source thread (a quoted reminder, a follow-up, the user's chat request, a restart) is a
  `kclaw-authored` event with a `parent` story.
- Each persona has one phone action from its AndroidWorld template, attached to the story whose dated event it
  concerns. The calendar fixture is restored before each persona and each build.

## 7. Scoring

- Each checkpoint records the evidence IDs available by then, the owner (`persona`, `other`, `nobody`), the
  expected KatchUp card state, whether a push is `required`, `allowed` or `forbidden`, and an observation
  deadline. `week.json` (replay input) never holds a checkpoint. `expected.json` holds them.
- "Visible in KatchUp" and "pushed a notification" are scored apart.
- A checkpoint marked `needs_review` is not scored until a second, independent reviewer agrees or rewrites it.
- Counts, each with its denominator:
  - missed request: a card expected `open` for a persona-owned request is absent at its deadline;
  - false alert: a push where push is `forbidden`, and, counted apart, a false card where the card is expected `absent`;
  - incorrect update: after a change or a completion, the card still shows the old state at the deadline;
  - action errors, following AndroidWorld's addition and removal integrity checks on the calendar provider: an
    action with zero matching rows, more than one matching row, or any other row added, removed or changed. A
    duplicate is more than one.
- Latency (evidence event to the first observed card or push) and model calls are reported apart from the counts.

## 8. Sealing

- Test inputs, labels, selections and per-case outcomes stay outside the repository, in a sealed folder written
  only by a separate curation or evaluation context. The repository holds their SHA-256 digests and coverage
  counts.
- They stay sealed until prompts, thresholds and the candidate build are frozen. A test failure that later
  informs a fix becomes a permanent regression case, and the next independent evaluation draws a fresh
  case from the frozen reserve.
- This is a regression benchmark of deliberately selected cases. Its rates are not production failure rates.
