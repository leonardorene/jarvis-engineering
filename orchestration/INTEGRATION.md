# Integrated candidate (v0.5 + v0.6–v1.0), offline

Branch `codex/jarvis-integration-candidate`, built from PR #4 (`2274c96`, v0.5) with PR #5 (`adf9d33`, v0.6–v1.0) merged in. Neither PR branch was modified and nothing was merged remotely, released or activated. Cost R$ 0. Every capability below is **OFFLINE_VALIDATED**; nothing is LIVE_REAL.

## Flow and owners (one implementation per step)
| Step | Owner | Module |
| --- | --- | --- |
| Discovery, readiness, graph, risk, reconciliation, priority | v0.5 | `intel/*`, `jarvis_intel.py` |
| Context | existing | `economy.py` (mission carries the same plan), `knowledge.py` retrieval |
| Planning | v0.5 | `intel/planner.py` → `contracts/mission.schema.json` |
| Routing + 20% reserve | v0.4 | `providers.py`, `contracts/provider-policy.json` (the only reserve definition; `efficiency.py` reads it) |
| Budget, ledger, advisors | v0.6 | `efficiency.py` |
| Checkpoint, recovery | v0.4 | `resilience.py` |
| Validation | v0.3 | `validate.py` (mission gates drive the execution record) |
| Learning | v0.7 | `knowledge.py` |
| Health, release readiness, alerts | v0.8 | `proactive.py` — consumes the v0.5 analysis; blocked/divergence/next-mission/dependency logic was removed from it |
| CLI, events, install/upgrade/rollback, doctor, smoke | v0.9 | `jarvis.py` (`jarvis intel …` delegates to `jarvis_intel.py`) |
| End-to-end | v1.0 | `e2e.py` |

## Deduplication
- Reserve percent: one source (`provider-policy.json`); removed from `efficiency-policy.json`.
- Blocked tasks, pending dependencies, divergences, next missions: v0.5 only; `proactive.py` no longer recomputes them.
- Parallel batching: `efficiency.parallelism_advice`, fed by v0.5 explicit edges and scope conflicts.
- CLI: a single `jarvis` entry point; v0.5's CLI is delegated to, not copied.
- Install: `installer/install.py` installs provider memory hooks (home directories, with backup rollback); `jarvis.py install` only deploys this platform payload into an explicit target with versioned directories, hash verification and rollback. Different targets, no overlap; neither activates anything globally.

## End-to-end harness (`e2e.py`, tests in `tests/test_platform.py`)
Positive: 12 stages on the v0.5 fixtures; the mission contract and its quality gates drive the execution record. Recovery: tampered checkpoint file detected and restored. Negative (each stops at the named stage and marks the mission blocked): no authorization context (discovery), provider quota inside the reserve (readiness), conservation mode without operator authorization (routing), missing required gate (validation). The executor is a deterministic stand-in.

## Integrated health report (private)
Generated from the real v0.5 analysis output (Sinali backlog + four repos, read-only). The raw snapshot export was no longer on disk, so the analysis output was used. The report is stored outside the repo (`~/.jarvis-platform/private/`, mode 700) and not committed. Aggregate numbers are kept only in the private report (the independent review flagged backlog metrics in a repo doc as operational metadata). Headline: nothing ready (every refinement reason is missing scope), many merged-PR/open-issue divergences, release not ready. Recommendation: refine specs with Scope/Repos, then supply authorization/workspace/claims context.

## Evidence
`python3 -m unittest discover -s orchestration/tests` (193), `memory-core` (22), `installer` (7), `scripts/check_contract.py`, `jarvis.py smoke` (7 steps) all pass locally.

## Remaining acceptance criteria
1. Cross-provider validation (Codex ⇄ Copilot delegation/return, shared memory, ownership transfer, independent cross-provider review): BLOCKED — Codex 5h window at 100% (resets 20:42Z), Claude weekly window at 100%. Re-check once after reset.
2. Memory Core lock-timeout flake: handled in PR #6 (not duplicated here).
3. Raw real snapshot re-export (read-only) to rerun the report with full data; live Linear adapter needs credentials and authorization.
4. Real-project validation, merge order of PRs #3/#4/#5/#6, tags and release: operator decisions.

## Operational limitation (Traycer)
The `create` and `edit` tools began refusing every write ("already authorized … second time") partway through the session, as in the v0.5 session. With explicit operator authorization, files in the integration worktree were written through Bash.

## Follow-up hardening (post independent confirmation of b8c50d7)
- `jarvis route` validates every provider record (`providers.check_record`); any invalid record, empty or non-list registry blocks admission (`invalid_registry`, exit 1, no event emitted).
- `release_readiness` needs affirmative evidence per required issue (closed, `merged: true`, declared quality profile with every gate `pass`) and a non-empty CI history; empty CI or missing evidence is never success.
- Event log: `fcntl.flock` around sequence generation + append (POSIX only); tested with 6 concurrent processes.
- Smoke runs the E2E harness from the installed payload (install, upgrade, rollback) and requires it to import from the installed tree.
- **Dependency on PR #6**: the Memory Core concurrency fix is developed in another session (PR #6). This branch neither includes nor duplicates it; the Memory Core lock-timeout flake stays open here until #6 is integrated.

## PR #6 incorporated and scheduled continuation
- PR #6 (`d51bc79`, Memory Core lock fix, CI green, still open) merged into this branch at `9f52825` (no conflicts). Suites: 191 orchestration, 34 memory-core, 7 installer, `check_contract`, smoke (7/7) pass.
- One-shot launchd job `com.jarvis.v1-final-validation` (user agent) fires 2026-11-29 17:45 America/Sao_Paulo (20:45Z; Codex 5h window reset is ~20:42:44Z). `fire.sh` runs `traycer agent send` to the coordinator agent of this Task (resume of the same session), guarded by an atomic `fired.lock` marker, then unloads itself and deletes its plist. Files: `~/.jarvis-platform/schedule/{fire.sh,mission.txt,fire.log}`.
- Cancel: `launchctl bootout gui/$(id -u)/com.jarvis.v1-final-validation; rm -f ~/Library/LaunchAgents/com.jarvis.v1-final-validation.plist`. To block a run that already loaded: `mkdir ~/.jarvis-platform/schedule/fired.lock`.
- Caveat: delivery of a message to the coordinator from the launchd context is unverified until it fires (a dry run could not be performed without waking the agent). If `fired.lock/result` says `failed`, see `fire.log`; the fallback is a manual resume with the contents of `mission.txt`.

## Independent Codex review (gpt-6.2-sol, High, agent deb9335a, fresh telemetry 20:45Z: 5h 0%, 7d 31%)
Fixed in this branch: (a) budget/route boundary mismatch: `efficiency.plan_budget` now admits exactly 20% remaining like `providers._usable` (v0.4 pins 80% used = degraded); (b) release readiness also requires `completed: true` (a canceled issue is `closed` in v0.5 and no longer passes); (c) `agent.state` events require `agent_id`/`state`; reads take a shared lock; (d) install/rollback serialized with a lock so concurrent upgrades keep the predecessor chain; (e) smoke count corrected (7 steps).
Open, not fixed (recorded as limitations):
- `jarvis route` admits on provider health only: no task capabilities, workspace authorization or future-dated-observation check from `validate.py`'s route contract. It is a provider gate, not full admission.
- release evidence is caller-supplied (`profile`, CI by check name, no release revision binding); the unified `health` command supplies none, so release is always not-ready there.
- e2e validation covers only the declared profile gates (not extra mission gates such as `core_e2e`); recovery restores a hard-coded synthetic value, so it proves tamper detection, not checkpoint-backed restoration; the reserve scenario depends on registry row order.
- install hashes the staged copy as its own baseline (no source-to-copy proof).
- `examples/providers-2026-11-29.json` (from v0.4) holds operator account-usage metadata; operator to decide whether to sanitize before any public release.
