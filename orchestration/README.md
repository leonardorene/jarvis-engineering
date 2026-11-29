# Jarvis orchestration contracts — proposed v0.3.0

These are portable records and offline gates. They do not dispatch agents, alter Traycer settings, install hooks, or inspect operational transcripts. Keep records in a task artifact store chosen by the operator; never put a live task's private data in this repository. JSON Schema draft 2020-12 describes the shape; `validate.py` checks its used subset and the cross-field gates without dependencies.

## Capability audit and evidence boundary

On 2026-11-29, the installed Traycer CLI 1.5.4 `--help` exposed `agent create` (harness/model/reasoning), `selection-guide`, model/profile/rate-limit queries, `agent role`, `agent send --expect-reply` and `--response-id`, `agent fork` from the latest checkpoint, `agent configure` for future GUI turns, and `agent stop`. This is interface evidence, not a live execution test. Traycer's [official documentation](https://docs.traycer.ai/settings/agents) describes agent selection; its [CLI reference](https://docs.traycer.ai/cli/commands) describes native commands. Use the installed CLI's current help when executing because capabilities and model IDs can change.

Owner-reported Sinali evidence from 2026-11-29 covers model selection, provider delegation, conflict handling, shared-memory recovery, and independent QA in the ongoing SPT-94 run. This repository does not reproduce or verify that run. Native fallback and automatic return from delegated results remain unverified here. No Traycer commands that create, send, stop, configure, or claim were run for these contracts.

## Handoff and lifecycle

`contracts/execution.schema.json` records the task source, executor and coordinator, independent reviewer, exact worktree revision, artifact references, evidence, tests, acceptance, blockers, state and next action. References point to already controlled artifacts; no transcript, credential or source-code body belongs in this record. A `passed` check must name observed evidence; reported and simulated evidence cannot mark it passed. A required `waived` or `not_applicable` check must name an explicit owner decision or scope rationale as evidence; neither is counted as a pass. `complete` rejects missing acceptance criteria, open mandatory checks, open review and blockers. A required independent review cannot be passed by the executor.

`contracts/lifecycle.json` is the allowed transition graph. The coordinator records a new handoff at each ownership or state change, verifies the old and new revisions, and checks `validate_transition(old, new)` before accepting it. A delegated executor returns its structured result through the native `agent send --response-id` when a reply thread exists. The coordinator consumes the result, verifies evidence and resumes the next state; `agent inbox` can recover delivered messages. A message without a reply thread requires an explicit coordinator follow-up and must not be treated as automatic return. These are procedural contracts, not an event listener.

## Model routing

`contracts/routing-policy.json` declares the selection factors and gates. Use Traycer's native selection guide, current harness/model list, profile and rate-limit state. Record the selection rationale in the task artifact. Choose by task complexity, type and required capabilities (tools, workspace access, code review, context length), then check current availability and utilization limits. Preserve context by continuing an existing suitable agent when safe; use a checkpoint/fork or a compact handoff when changing executors. Historical quality is a tie-breaker only when comparable measured results exist; absent data is `unknown`, never an invented score. Reserve an independent reviewer for risky or acceptance-sensitive changes. Prefer fewer delegations when concurrent quota is constrained. Never hard-code a provider or model ID in policy. Roles are coordination signals, not exclusive locks: verify ownership and resolve overlap before write work. Permission mode must follow the current user's authorization and Traycer's current guide, with explicit mode on any future agent creation.

## Quality gates and metrics

Before completion, map each mandatory acceptance criterion to a test or manual check and its environment/revision evidence. Unit checks alone cannot discharge required integration, E2E or user-journey checks. Record each required check as `pending`, `failed`, or `blocked` until observed. Keep CI, deploy, runtime and user-journey evidence separate. `contracts/metrics.schema.json` stores provider/model/reasoning, elapsed time, token counts when available, delegation and human intervention counts, review/rework cycles, test and acceptance counts, and outcome. Unknown duration/tokens are `null`, not zero. A count of zero means it was measured. Metrics are per task attempt and should be aggregated only with explicit provenance.

## Fallback

`contracts/fallback.schema.json` describes a controlled executor change. First save a compact checkpoint and evidence references, establish the old agent's actual status, stop an in-progress turn if necessary, and verify it is inactive. Then transfer ownership, verify the new claim and workspace/revision, and deliver the handoff through Traycer's native agent mechanism. Because role claims are not locks, overlapping claims must be resolved explicitly. Do not delete the old worktree, transcript or evidence. Limit attempts; a limit breach stays blocked for human review. `transferred` is invalid until previous stop and new ownership are verified. This flow is designed but has **not** passed a live fallback drill.

## Local validation

`python3 -m unittest discover -s orchestration/tests -v` runs fixture-only semantic tests. `python3 orchestration/validate.py execution path/to/record.json` validates a sanitized record; `metrics` and `fallback` are also accepted. No live provider or vault is contacted.
