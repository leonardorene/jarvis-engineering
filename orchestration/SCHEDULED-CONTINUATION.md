# Scheduled continuation runbook

Purpose: resume one bounded validation task at a chosen time, without a permanent daemon.

## Prepare

1. Confirm the exact task, workspace, recipient agent, allowed actions, cost ceiling and stop conditions in a short mission file.
2. Refresh provider telemetry immediately before scheduling. Apply `provider-policy.json`: 5% on percentage-native weekly windows and 20% on short windows and legacy quota. At 90% weekly used, defer new work without a verified complete-increment plan; at 95%, suspend new execution. If eligibility is unknown or stale, do not schedule provider work. Security suspensions remain in force.
3. Create one launchd user-agent plist with a unique label, one `StartCalendarInterval`, `RunAtLoad=false`, and no `KeepAlive`. Point stdout/stderr at a private log directory with restrictive permissions.
4. The launcher must atomically create a `fired.lock` marker before delivering exactly one resume message. If the marker exists, exit without delivery. It must not retry or start another provider.
5. Load the one-shot job only after checking the rendered plist, script, mission file and destination. Record the scheduled time and expected provider reserve.

For a macOS user agent, the reusable control sequence is:

```sh
chmod 700 "$schedule_dir" "$launcher"
chmod 600 "$mission_file" "$plist"
launchctl bootstrap "gui/$(id -u)" "$plist"
launchctl print "gui/$(id -u)/$label"
```

Set `schedule_dir`, `launcher`, `mission_file`, `plist` and `label` to reviewed, task-specific values before running these commands. The plist's `ProgramArguments` must point to the launcher and its `StartCalendarInterval` must name one future local time. Do not set `KeepAlive` or `StartInterval`.

## Observe and close

1. After the scheduled time, verify the lock marker, exit status, log and returned work checkpoint independently. A launched process alone does not prove delivery or task completion.
2. Unload the launch agent and remove its plist and launcher after the single delivery. Keep the mission and evidence needed for audit; remove no unrelated state.
3. If cancelled before firing, unload by label and remove only the reviewed job files. If delivery is ambiguous, do not reschedule automatically; inspect the log and agent transcript first.
4. Record measured duration, interventions and observed provider usage. Keep unavailable values `null`; do not infer quota consumption from a completed run.

This procedure has no polling loop, retry daemon or background service. Any later continuation is a new, separately reviewed one-shot job.

```sh
launchctl bootout "gui/$(id -u)/$label"
```

Run the `bootout` only for the reviewed label. A missing service after self-removal is the expected end state; confirm the `fired.lock` and delivery evidence separately.
