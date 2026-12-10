# Running the week benchmark on the reference phone

One persona at a time, on one phone, with the same fixture state before every persona and every build.
Nothing here has run on hardware yet. The commands marked **verify** are the ones most likely to need a fix on the
first device run.

## 0. What you need

- The reference test phone named in the team docs (Samsung userdebug, `su 0` available). Run
  `export SERIAL=<its serial>` first; every command below uses it. Never pick
  a phone just because `adb devices` lists it.
- Two exact `dogfoodUser` APKs: the trusted reference build and the candidate. Record `shasum -a 256` of each.
- A JSON file describing the configuration under test (reader model, route, prompt version, thresholds), passed
  as `--config`. The run records it next to the APK hash, the device fingerprint and the dataset digest.
- The validation weeks in `dataset/validation/`, or the sealed test weeks (evaluation context only, section 6).

## 1. Prepare the phone once

```bash
adb -s $SERIAL shell content query --uri content://com.android.calendar/calendars --projection _id:name:account_type:visible
```

Pick the calendar Eevee writes to and pass its `_id` as `--calendar-id`. The calendar check compares every
visible event row, as AndroidWorld does, so other calendars stay in the snapshot but must not change.

Install the APK under test with the KClaw repository's `scripts/dogfood-sideload-setup.sh <apk>` and finish Eevee's setup. Then save the
app's state as the fixture (**verify**; see `.claude/skills/staging-device-state/SKILL.md` in the KClaw repository for owner, mode and
SELinux context):

```bash
adb -s $SERIAL shell su 0 am force-stop com.kclaw.agent
adb -s $SERIAL shell su 0 tar -czf /data/local/tmp/kclaw-fixture.tgz -C /data/data com.kclaw.agent
```

## 2. Before each persona and each build: restore the fixture

```bash
adb -s $SERIAL shell su 0 am force-stop com.kclaw.agent
adb -s $SERIAL shell su 0 sh -c 'rm -rf /data/data/com.kclaw.agent/* && tar -xzf /data/local/tmp/kclaw-fixture.tgz -C /data/data && chown -R $(stat -c %u:%g /data/data/com.kclaw.agent) /data/data/com.kclaw.agent && restorecon -R /data/data/com.kclaw.agent'
adb -s $SERIAL shell am start -n com.kclaw.agent/.ui.HomeActivity
```

The replay itself restores the calendar. At the end it deletes every event created since its first snapshot,
and it re-inserts the persona's fixture rows at the start.

## 3. Rehearse, then run one persona

```bash
cd kclaw-week-bench
python3 -I replay.py plan --week dataset/validation/val-a/week.json --expected dataset/validation/val-a/expected.json --tz Asia/Seoul > /tmp/val-a.plan
python3 -I replay.py run --week dataset/validation/val-a/week.json --expected dataset/validation/val-a/expected.json --serial $SERIAL --apk <apk> --config <config.json> --calendar-id <id> --out runs/<build>-val-a-<date>
```

- `plan` prints every device command with its replay time. Read it once per dataset version.
- The week is anchored on the Monday of the current week unless `--anchor` says otherwise. Run the reference
  and the candidate with the same `--anchor`, so they see identical text.
- Fast replay sets the device clock with `su 0 cmd alarm set-time` (**verify**) and turns automatic time off
  until the run ends. The overnight segment runs at real speed, about nine hours, with the battery reported as
  unplugged so the phone can doze. Leave the phone alone during it.
- Mail arrives as messaging-style notifications in the story's conversation, with the thread so far. Your own
  replies are sent with an empty sender (**verify** that the shell posts them as the device owner's).
- The chat request fills Eevee's input box through the share intent, then presses Enter (**verify**). If Enter
  does not send, rerun with `--operator` and tap Send when prompted.
- A restart kills the app process as root (`kill -9`), which models a crash or a low-memory kill. It does not
  force-stop the app, because a force-stopped app loses its alarms.
- Background notifications that the source removed inside the window are snoozed for a week, since the shell has
  no cancel command (**verify** that KClaw's listener sees a removal).

## 4. After each persona

1. In Eevee, use Send Logs. Unzip the `kclaw_metrics_export-*.zip` into an empty folder and copy its
   `llm-calls-*.jsonl` files into `runs/<run>/llm-calls/`.
2. Score it:

```bash
python3 -I score.py --expected dataset/validation/val-a/expected.json --run runs/<run> --json runs/<run>/score.json
```

Score several personas together by repeating `--expected` and `--run` in the same order.

## 5. Reading the score

The first five lines are the counts `RULES.md` section 7 names. The supplementary line is diagnostic.

| Line | Numerator / denominator |
|---|---|
| `missed_request` | persona-owned `open` checkpoints with no card for the story by the deadline / those checkpoints |
| `false_alert` | `forbidden` checkpoints with a push for the story in their interval / `forbidden` checkpoints |
| `false_card` | `absent` checkpoints where a card for the story appeared at any poll up to the deadline / `absent` checkpoints |
| `incorrect_update` | `updated` checkpoints without the revised facts, plus `closed` checkpoints with the card still up / both |
| duplicate actions | calendar checks (after the chat, after the restart, at week end) with the target row more than once / checks |
| background false alerts | pushes that name a background contact / background posts |
| pushes answering the chat request | pushes first seen between the chat and the after-restart check. They belong to the action, never to a story, and are listed for reading |
| supplementary `wrong_card_content` | of the cards shown, those missing a `must_mention` or showing a `must_not_mention` / cards shown where content is checked |
| supplementary `missed_tracking` | `open` checkpoints owned by someone else (the persona is waiting) with no card / those checkpoints |
| supplementary `missed_push` | `required` checkpoints with no push for the story / `required` checkpoints |
| latency, model calls | reported apart. Latency is bounded below by poll spacing. Model calls come from the export |

Each checkpoint owns its own stretch of time: from the end of the story's previous checkpoint to its deadline, cut
short by the story's next message, which a later checkpoint judges. So a card or push is never counted for two
checkpoints, and a push about a newer message is never charged to an older checkpoint. Card states are read at
the polls from the checkpoint's time to that end.

A checkpoint marked `needs_review` is not scored. One with no poll in its window counts as `unobserved`. Fix the
replay rather than read past it.

## 6. The test split

Test weeks live in the sealed folder, outside the repository. Only an evaluation context runs them, after the
prompts, thresholds and candidate build are frozen. The tuning side sees `manifests/sealed-test.json` (digests and
coverage counts) and, after the frozen evaluation, the totals. A test failure that later informs a fix becomes a
permanent regression case. The next independent evaluation draws a fresh case from the frozen reserve.
