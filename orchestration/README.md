# Jarvis orchestration contracts — proposed v0.3.0

For the v1.1 weekly decision and its offline implementation status, see [WEEKLY-BUDGET-POLICY.md](WEEKLY-BUDGET-POLICY.md). Its 5% weekly reserve applies only to percentage-native weekly windows; the 20% short-window and legacy quota gate remains. Dated v1.0 evidence below describes the earlier policy.

Current integrated candidate: `INTEGRATION.md` and `FINAL-RC.md`. One-shot operational continuation: `SCHEDULED-CONTINUATION.md`.

These are portable records and offline gates. They do not dispatch agents, alter Traycer settings, install hooks, or inspect operational transcripts. Keep records in a task artifact store chosen by the operator; never put a live task's private data in this repository. JSON Schema draft 2020-12 describes the shape; `validate.py` checks its used subset and the cross-field gates without dependencies.

## Capability audit and evidence boundary

On 2026-11-29, the installed Traycer CLI 1.5.4 `--help` exposed `agent create` (harness/model/reasoning), `selection-guide`, model/profile/rate-limit queries, `agent role`, `agent send --expect-reply` and `--response-id`, `agent fork` from the latest checkpoint, `agent configure` for future GUI turns, and `agent stop`. This is interface evidence, not a live execution test. Traycer's [official documentation](https://docs.traycer.ai/settings/agents) describes agent selection; its [CLI reference](https://docs.traycer.ai/cli/commands) describes native commands. Use the installed CLI's current help when executing because capabilities and model IDs can change.

Owner-reported Sinali activity is outside this repository’s validation scope. This project makes no claim that a Sinali mission was accepted or executed by this release candidate. A controlled same-provider ownership transfer (Copilot to Copilot, simulated reason, one attempt) passed on 2026-11-29; see `evidence/ownership-transfer-2026-11-29/README.md`. Native fallback between providers remains unverified here. Automatic return was observed in two controlled drills on 2026-11-29 (one `create`, one `send --expect-reply` each; no stop, configure, claim or fallback was run); see `evidence/return-drill-2026-11-29/README.md`. Run 1 (`folderless` executor) failed the task; run 2 (executor bound with native `traycer agent create --cwd <repo>`) passed it. `folderless` is a hypothesis for run 1, not a proven cause. Tokens, cost, quota use and measured latency are `null`; no provider-account usage metadata is distributed.

## Handoff and lifecycle

`contracts/execution.schema.json` records the task source, executor and coordinator, independent reviewer, exact worktree revision, artifact references, evidence, tests, acceptance, blockers, state and next action. References point to already controlled artifacts; no transcript, credential or source-code body belongs in this record. A `passed` check must name observed evidence; reported and simulated evidence cannot mark it passed. A required `waived` or `not_applicable` check must name an explicit owner decision or scope rationale as evidence; neither is counted as a pass. `contracts/quality-policy.json` requires different focused and E2E gates for declared task profiles; the coordinator must choose the profile from the actual work scope. `complete` rejects missing acceptance criteria, missing profile gates, open mandatory checks, open review and blockers. A required independent review cannot be passed by the executor.

`contracts/lifecycle.json` is the allowed transition graph. The coordinator records a new handoff at each ownership or state change and runs `validate.py handoff` against both records, passing `--mission <canonical-mission.json>` for a transition to `complete`. This checks task identity, allowed transition, coordinator continuity, required gates, existing artifact/evidence/check references, and a verified transfer when the executor changes. A delegated executor returns its structured result through the native `agent send --response-id` when a reply thread exists. The coordinator consumes the result, verifies evidence and resumes the next state; `agent inbox` can recover delivered messages. A message without a reply thread requires an explicit coordinator follow-up and must not be treated as automatic return. These are procedural contracts, not an event listener.


### Binding a workspace

Create executors with the native CLI and `--cwd <repo>` (optionally `--workspace-path`/`--workspace-entry`); verify `dir` in `agent list` before delegating. In the drill session the `traycer_create_agent` MCP tool rejected a path-based workspace object while the CLI succeeded. Do not use `folderless` for write tasks. Ownership transfer and provider fallback: `RUNBOOK-TRANSFER.md`.

## Model routing

`contracts/routing-policy.json` declares the selection factors and gates; `contracts/route.schema.json` records one candidate decision. Use Traycer's native selection guide, current harness/model list and fresh profile rate-limit query when available. Record the selection rationale and source reference. `admit` requires usable availability and quota from fresh, unexpired Traycer observations; unavailable, exhausted, cached-only or unknown quota means `defer`. A cached profile status is context, not admission proof. Choose by task complexity, type and required capabilities (tools, workspace access, code review, context length), then check current availability and utilization limits. Preserve context by continuing an existing suitable agent when safe; use a checkpoint/fork or a compact handoff when changing executors. Historical quality is a tie-breaker only when comparable measured results exist; absent data is `unknown`, never an invented score. Reserve an independent reviewer for risky or acceptance-sensitive changes. Prefer fewer delegations when concurrent quota is constrained. Never hard-code a provider or model ID in policy. Roles are coordination signals, not exclusive locks, and only the holder can relinquish its own claim (a coordinator's attempt is refused; Traycer 1.5.4 help shows no force-release or orphan recovery): verify ownership and resolve overlap before write work. Permission mode must follow the current user's authorization and Traycer's current guide, with explicit mode on any future agent creation.

`jarvis route REGISTRY --mission MISSION.json --context CONTEXT.json [--event-mission ID]` admits or defers one canonical mission. The context follows `contracts/route-context.schema.json` and is bound to the mission by `task_id` and `mission_digest` (`providers.mission_digest`). Each candidate needs a fresh observation with capabilities, an authorized read+write workspace on exactly the mission scopes and a worktree. No claim, whoever declares it, may overlap those scopes or that worktree (the declared agent is unauthenticated and exempts nothing), and provider auth, availability and quota must be fresh telemetry outside the per-window reserve in `provider-policy.json`. The lowest sufficient tier wins. Unknown, stale, malformed or conflicting input defers. The context is operator-supplied, trusted as declared and not authenticated; admission is not access control. Rules, matrix and limits are in [ROUTE-ADMISSION.md](ROUTE-ADMISSION.md).

## Quality gates and metrics

Before completion, map each mandatory acceptance criterion to a test or manual check and its environment/revision evidence. Unit checks alone cannot discharge required integration, E2E or user-journey checks. Record each required check as `pending`, `failed`, or `blocked` until observed. Keep CI, deploy, runtime and user-journey evidence separate. `contracts/metrics.schema.json` stores provider/model/reasoning, elapsed time, token counts when available, delegation and human intervention counts, review/rework cycles, test and acceptance counts, and outcome. Unknown measurements are `null`, not zero. Every non-null measurement, including zero, requires a referenced observed source artifact. A self-declared source is still subject to independent review; this validator establishes provenance structure, not the truth of external telemetry. Metrics are per task attempt and should be aggregated only with explicit provenance.

## Fallback

`contracts/fallback.schema.json` describes a controlled executor change. First save a compact checkpoint and evidence references, establish the old agent's actual status, stop an in-progress turn if necessary, and verify it is inactive. Release the previous role and verify its absence, then claim the new role, verify it and the workspace/revision, and deliver the handoff through Traycer's native agent mechanism. Because role claims are not locks, overlapping claims must be resolved explicitly. Do not delete the old worktree, transcript or evidence. The schema caps fallback attempts at three; a breach stays blocked for human review. `transferred` requires observed stop, release and new claim references in the handoff. This flow is designed but has **not** passed a live fallback drill.

## Local validation

`python3 -m unittest discover -s orchestration/tests -v` runs fixture-only semantic tests. `python3 orchestration/validate.py execution path/to/record.json --mission canonical-mission.json` validates completion against the mission; without `--mission` it checks only the record; `route`, `metrics` and `fallback` are also accepted. `python3 orchestration/validate.py handoff previous.json current.json --transfer fallback.json --mission canonical-mission.json` checks continuity through completion. See `SCENARIOS.md` for controlled native drills; no live provider or vault is contacted by this test suite.

`contracts/cost-policy.json` makes cost-aware execution explicit: deterministic checks first, then the cheapest sufficient model with proportional reasoning, routed by availability/quota with authorized provider fallback, preventive checkpoints, per-responsibility context budgets, compact handoffs, reuse, risk-proportional review, justified parallelism, at most 3 attempts and 2 rework cycles. Target incremental cost is R$ 0 beyond existing subscriptions; paid per-token APIs, extra credits and dedicated services need explicit authorization. Unobserved cost, token or quota values stay `null`.

## Cost policy enforcement

`contracts/cost.schema.json` is the per-task compliance record; `python3 orchestration/validate.py cost record.json` checks it against `cost-policy.json`.

| Rule | Checked by |
| --- | --- |
| Spend needs an authorization reference; attempt and rework limits; unavailable provider cannot proceed; completion needs evidence; context usage over budget (only when `used_tokens` has a `source_ref`) | Validator (deterministic, given the record) |
| `route` admission freshness, null-unless-observed metrics, independent review, handoff and fallback gates | Existing validators |
| Truthfulness of the recorded values, choice of cheapest sufficient model, reasoning level, risk-proportional review, justified parallelism, reuse of agents and context, preventive checkpoint timing | Coordinator judgment |
| Actual spend, tokens, context size and quota consumption | Not provable without provider telemetry; record `null`, never estimate |

## Starting a new Traycer session

No orchestrator, daemon or service is added. In a new session the coordinator: (1) reads the policy files in `contracts/`; (2) records a `route` per candidate from Traycer's fresh catalog and quota view and admits only on `admit`; (3) keeps an `execution` record as the compact handoff and checkpoints it before quota exhaustion or an executor change; (4) fills a `cost` record and runs `validate.py` for `route`, `execution`, `cost` before declaring completion. Nothing here is activated in the operational installation.

## Operational semantics and hardening

- **Record validation vs enforcement:** `validate.py cost` only proves a submitted record is internally consistent with `cost-policy.json` (the CLI says so). It cannot prove the record is true or stop spend; enforcement stays with the coordinator and the provider's own limits.
- **Coordinator transfer:** `validate.py handoff prev.json cur.json --coordinator-transfer grant.json` accepts a coordinator change only when the grant (`previous_coordinator_id`, `new_coordinator_id`, `authorization_ref`) matches and the authorization is observed evidence in the new record. Executor, reviewer, artifacts and evidence remain subject to the existing preservation checks.
- **Quota reliability:** whether Traycer's `agent profile-rate-limits` is reliable is **unverified**; the Traycer CLI 1.5.4 is on PATH (`~/.traycer/cli/bin/traycer`, observed 2026-11-29; the earlier "not on PATH" claim was stale), but Copilot rate limits return `unsupported_provider`. Policy: unknown or cached availability/quota means `defer`; never infer headroom. An existing agent may continue only with explicit owner authorization.
- **Fallback attempts:** `max_attempts` in a fallback record must equal `cost-policy.json`'s value (3).
- **Economic modes** (`economy`, `standard`, `high_risk`) and `checkpoint_triggers` are declared in `cost-policy.json` as coordinator guidance. They are not validated and nothing is activated.
- **Rollback (installer, v0.2.1 PR):** backups created before v0.2.1 lack `installed_sha256`; rollback now accepts them when the target matches what this installer would write, and still refuses concurrent edits.

## v0.4/v0.6 increments (separate branch)

Resilience, provider-state and economy helpers live on `codex/jarvis-v0.4-resilience`, not in the v0.3.0 candidate. See `V04-V06-INCREMENTS.md`.

## v0.5 Engineering Intelligence (separate branch)

Read-only backlog analysis, readiness, risk, mission planning, reconciliation and prioritization: see `INTEL-V05.md` and `jarvis_intel.py`.
