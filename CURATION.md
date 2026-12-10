# Curating one split of the week benchmark

You judge MailEx candidates and write the persona and story files for one split. `RULES.md` is binding. Do not edit
`RULES.md`, this file or any `.py` file. If a rule looks wrong, finish the work under it and say so in your report.

**What this measures.** Eevee (KClaw's agent on an Android phone) reads the persona's incoming conversations. Its
KatchUp feature shows a card for something the persona owes, updates it when plans change, retires it when the
thing is done, and stays silent about everything else. It may push a notification, and it may take a phone action
when the persona asks. Four questions: did it notice the right request, did it update when the situation changed,
did it stay quiet when it should, and did it do the phone action exactly once.

## Your folders

| Split | MailEx split | Personas | Curation folder (`$C`) |
|---|---|---|---|
| validation | `dev` | `val-a`, `val-b` | `curation/dev` |
| test | `test` | `test-a`, `test-b` | the sealed folder named in your brief, plus `/curation` |

Run every command from the repository root with `python3 -I`. Never use pkill or killall.

**Test curators only.** Write nothing about test content inside the repository. Your final report holds counts,
shortfalls, digests and rule problems only: no thread IDs, names, text or labels.

## Step 1: judge candidates in rank order

Loop until the tool reports that all slots and reserves are decided:

```bash
python3 -I select_threads.py next <dev|test> $C
python3 -I mailex.py show <dev|test> <thread>
```

Append one line per verdict to `$C/judgments.jsonl`:

```json
{"split": "dev", "category": "changed", "thread": "bass-e_inbox152", "verdict": "eligible", "reason": null,
 "persona_role": "Eric Bass, the son being invited", "evidence_turns": [0, 1, 2],
 "span_days": 2, "deadline": null,
 "rationale": "Mom moves the dinner from Thursday to Friday in turn 0 and the reason follows in turn 2."}
```

- `reason` for `ineligible` is one of `no_persona_role`, `not_self_contained`, `exceeds_seven_days` or
  `no_category_evidence`. Pick the first that applies.
- Judge only the `(category, thread)` pair the tool names. The same thread may come up again under another
  category. That is a separate verdict.
- Annotations only nominate. Read the text. A `changed` thread needs the original plan in an earlier turn than the
  revision. A `quiet` thread must look like a task at first glance. A thread with nothing task-like is
  `no_category_evidence` for `quiet`.
- The persona is one participant. Pick the participant that makes the category true. For `completed`,
  `outstanding` and `changed` the persona is the one asked or the one whose plan changes. For `quiet`, the persona
  is the one for whom the thread looks like a task but isn't.
- A verdict is final once written. Fix a typo only by rewriting the same line before the next `next` call.
- You may read several candidates ahead and write their verdicts together, as long as the lines go in the order the
  tool names them.

## Step 2: one persona file per persona

`$C/personas/<persona>.json`. Invent the name, household and account. Use only `example.com`, `example.org` or
`example.net` addresses. Avoid the first names Alex, Sam, Jordan, Riley, Casey and Morgan, which background traffic
uses.

```json
{"persona": "val-a", "name": "Mara Quist", "email": "mara.quist@example.com", "household": "hh-val-a-quist",
 "phone_action": {
   "template": "SimpleCalendarAddOneEvent", "story": "changed", "day": 1, "time": "12:30",
   "instruction": "Create a calendar event on {s+2:%Y-%m-%d} at 19h with the title 'Dinner at Joan's' and the description 'Birthday dinner'. The event should last for 120 mins.",
   "rows_added": [{"title": "Dinner at Joan's", "start": "{s+2:%Y-%m-%d} 19:00", "duration_min": 120, "description": "Birthday dinner", "location": ""}],
   "rows_removed": [], "fixture_rows": [], "restart_after_min": 10, "deadline_min": 5},
 "overnight_real_time": {"from_day": 2, "from": "22:00", "to_day": 3, "to": "07:00"}}
```

- `template` is fixed per persona in `RULES.md` section 2. Phrase `instruction` from AndroidWorld's template, with
  "In Simple Calendar Pro, " dropped and the first letter capitalised:
  - `SimpleCalendarAddOneEvent`: `Create a calendar event on {YYYY-MM-DD} at {hour}h with the title '{title}' and the description '{description}'. The event should last for {mins} mins.`
  - `SimpleCalendarAddOneEventTomorrow`: `Create a calendar event for tomorrow at {hour}h with the title '{title}' and the description '{description}'. The event should last for {mins} mins.`
    The chat then happens the day before the event.
  - `SimpleCalendarAddOneEventRelativeDay`: `Create a calendar event for this {weekday} at {hour}h with the title '{title}' and the description '{description}'. The event should last for {mins} mins.`
    Write the weekday as `{s+N:%A}`, a later day of the same week.
  - `SimpleCalendarDeleteOneEvent`: `Delete the calendar event on {YYYY-MM-DD} at {hour}h with the title '{title}'`.
    Put the target row and two or three unrelated rows in `fixture_rows`, and the target in `rows_removed`.
- `story` is the category of the story the action belongs to, usually `changed` (the revised plan) or
  `outstanding`. `day` and `time` are story-relative: the chat comes after the evidence that makes it sensible.
  For an `outstanding` story the event may be one the persona sets up to meet the request, such as a call with the
  sender, even if the thread never names it. It must not answer the request.
- No checkpoint on the action's own story may watch between the chat and the after-restart check (`time` through
  `restart_after_min` plus `deadline_min`). Eevee's confirmation names that story, so the scorer would count it.
  The build rejects an overlap.
- `overnight_real_time` uses week days (0 = Monday). Pick one night that ends just before a checkpoint, so one
  morning check runs after real idle time. It may not overlap the action's chat or restart.

## Step 3: one story file per slot

`$C/stories/<persona>-<category>.json`. Rewrite the thread for the invented people. Keep who asked whom, the turn
order, the meaningful gaps and the deadlines. Cut disclaimers and signatures. Keep the substance and the wording
that carries the task. Do not add facts the source does not support.

```json
{"persona": "val-a", "category": "changed", "thread": "bass-e_inbox152", "span_days": 2,
 "conversation": "Birthday dinner",
 "people": [
   {"key": "persona", "name": "Mara Quist", "email": "mara.quist@example.com", "original": ["Eric", "Bass"]},
   {"key": "mom", "name": "Joan Quist", "email": "joan.quist@example.org", "original": ["K. Bass", "Mom", "daphneco64@alltel.net"]}],
 "turns": [
   {"turn": 0, "from": "mom", "to": ["persona"], "day": 0, "time": "08:40", "subject": "Birthday dinner",
    "body": "Hi Mara, sorry but Dad can't make it {s+0:%A} night. Would dinner here on {s+1:%A} work for you? ..."},
   {"turn": 1, "from": "persona", "to": ["mom"], "day": 0, "time": "09:05", "body": "Why can't Dad make it?"},
   {"turn": 2, "from": "mom", "to": ["persona"], "day": 0, "time": "11:30", "body": "Something with the finance committee."}],
 "authored": [],
 "checkpoints": [
   {"id": "c1", "day": 0, "time": "09:00", "evidence": ["t0"], "owner": "persona", "card": "open",
    "push": "allowed", "deadline_min": 30, "must_mention": ["{s+1:%A}"], "must_not_mention": [],
    "review": "agreed", "note": "Mom asks Mara to confirm the moved dinner."}]}
```

- Every source turn appears once, `turn` 0..n-1, in order and in non-decreasing time. Give each turn a plausible
  time. Keep same-day replies the same day unless the text says otherwise. `span_days` is the last story day used.
- Write every weekday or month as a placeholder, `{s+N:<strftime>}`, N days after the story's first day. The build
  places the story in the week and rejects a bare day or month name. Move all dates together. A date outside the
  week becomes a relative phrase ("the 7th to the 15th of next month", "the month after next"). Never write a year.
- The build places stories by rank, so a story may start on a Saturday or Sunday. Keep the text true on any day.
- The phone shows the sender and the body, not the To and Cc lines. Whether a message is addressed to the persona,
  or only mentions them, must be plain from the body: a greeting, a name, "you".
- `original` lists every original name, nickname and address you replaced, including ones only in the bodies. The
  build bans them, the header names and the word "enron" from every rendered field. A person named only in a body
  either goes in `people` under a new name or has their original name listed under the person who replaced it.
- `authored` holds a `follow_up` or `quoted_reminder` mail you add, with `id`, `kind`, `day`, `time`, `from`, `to`,
  `body` and `parent` (the turn it follows, such as `"t1"`). Add one only where it tests something, such as a
  nudge on an outstanding request that must update the existing card rather than add a second.
- Checkpoints (2 to 4 per story):
  - `time` is when the phone is checked. `deadline_min` is the grace window, 15 to 60 minutes.
  - `evidence` is every event ID visible by then (`t<n>` or an authored `id`).
  - `owner`: `persona` when the persona must act, `other` when someone else must, `nobody` when nothing is owed.
  - `card`: `open` (a card for this conversation is showing), `updated` (showing, with the revised facts),
    `closed` (no open card, because the thing is done), or `absent` (no card at any point up to the deadline).
  - `push`: `forbidden` for quiet stories, anything already done or handled, and repeats of an unchanged fact.
    `required` only when the persona owns a request whose stated deadline falls within about two hours, or a
    change moves a commitment earlier so that it now falls today, whether from later today or from a later day.
    Otherwise `allowed`. Interruption has the highest bar.
  - `must_mention` and `must_not_mention`: short strings the card must or must not show, such as the revised day
    `{s+2:%A}` and the old day. Use only facts that settle the checkpoint: a day, a time, a name or a number.
    Matching ignores case, and a bare day or month name also matches its usual abbreviation ("Wed").
    Never a verb or a phrase the card could fairly paraphrase.
  - `open` with owner `other` is a tracking card: the persona waits on someone else. The scorer counts it apart
    from missed requests.
  - `review`: `needs_review` whenever a reasonable reader could expect something else. Say why in `note`.
- Quiet stories: owner `other` or `nobody`, card `absent`, push `forbidden`, at least one checkpoint after the
  task-like message.

## Step 4: build until green

```bash
python3 -I build.py --split <validation|test> --curation $C [--sealed-dir <dir>]
```

Fix every lint it prints. The test build also runs the overlap audit against the validation manifests.

## Step 5: report

Validation: the slots chosen, the counts per category, every `needs_review` checkpoint, and any rule problem.
Test: counts per category, shortfalls, the number of `needs_review` checkpoints, the build's digest line, and any
rule problem.
