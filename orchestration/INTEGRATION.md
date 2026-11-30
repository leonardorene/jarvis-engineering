# Integrated candidate (v0.5 + v0.6–v1.0), offline

Branch `codex/jarvis-integration-candidate`, built from PR #4 (`2274c96`, v0.5) with PR #5 (`adf9d33`, v0.6–v1.0) merged in. Neither PR branch was modified and nothing was merged remotely, released or activated. Cost R$ 0. Code paths are **OFFLINE_VALIDATED**; the prior multiprovider drills are **LIVE_SIMULATED**. Nothing is LIVE_REAL.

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
The historical real-data analysis and its report remain outside this repository. No snapshot, issue title, identifier, provider account observation, or real-backlog aggregate is distributed. This release candidate's tests use sanitized synthetic fixtures only.

## Evidence
Consolidated suite results and revision are recorded in `FINAL-RC.md` after this hardening pass.

## Remaining acceptance criteria
1. Real-project validation, merge order, tags and release remain human decisions. No Sinali mission is started by this PR.
2. Live Linear access remains an exported-input workflow; no credentials or connected live adapter are included.

## Operational limitation (Traycer)
The `create` and `edit` tools began refusing every write ("already authorized … second time") partway through the session, as in the v0.5 session. With explicit operator authorization, files in the integration worktree were written through Bash.

## Follow-up hardening (post independent confirmation of b8c50d7)
- `jarvis route` validates every provider record (`providers.check_record`); any invalid record, empty or non-list registry blocks admission (`invalid_registry`, exit 1, no event emitted).
- `release_readiness` needs affirmative evidence per required issue (closed, `merged: true`, declared quality profile with every gate `pass`) and a non-empty CI history; empty CI or missing evidence is never success.
- Event log: `fcntl.flock` around sequence generation + append (POSIX only); tested with 6 concurrent processes.
- Smoke runs the E2E harness from the installed payload (install, upgrade, rollback) and requires it to import from the installed tree.
- The Memory Core concurrency fix from PR #6 is included in this branch; its implementation remains owned by that PR.

## PR #6 incorporated and scheduled continuation
- PR #6 (`d51bc79`, Memory Core lock fix, CI green, still open) merged into this branch at `9f52825` (no conflicts). Suites: 191 orchestration, 34 memory-core, 7 installer, `check_contract`, smoke (7/7) pass.
- The one-shot launchd continuation fired and delivered the message to the coordinator in the earlier validation. It removed its job after the single trigger. The reusable procedure is in `SCHEDULED-CONTINUATION.md`; this pass did not schedule another job.

## Independent Codex review
Fixed in this branch: (a) budget/route boundary mismatch: `efficiency.plan_budget` now admits exactly 20% remaining like `providers._usable` (v0.4 pins 80% used = degraded); (b) release readiness also requires `completed: true` (a canceled issue is `closed` in v0.5 and no longer passes); (c) `agent.state` events require `agent_id`/`state`; reads take a shared lock; (d) install/rollback serialized with a lock so concurrent upgrades keep the predecessor chain; (e) smoke count corrected (7 steps).
Open limitations after this final hardening pass:
- `jarvis route` remains a provider eligibility gate; it does not consume mission capabilities, workspace authorization, or the full `route` contract.
- Release readiness still accepts caller-supplied evidence and does not bind checks to a target revision.
- Scheduled continuation was proven once on the host; rebuilding/running another launchd job is not part of this validation, and no permanent daemon is installed.

## Multiprovider validation (2026-11-29, disposable repo, not committed)
Routing: trigger = scheduled launchd continuation; provider eligibility was checked at the time and the 20% reserve policy remained in force. Provider usage details are deliberately omitted from this distributable report.
| Capability | Evidence | Status |
| --- | --- | --- |
| Delegation Copilot → Codex | agent `deb9335a` created and briefed; did work | LIVE_SIMULATED |
| Automatic return Codex → coordinator | replies delivered as agent messages (review, part 1 verdict) | LIVE_SIMULATED |
| Shared memory across providers | Codex recovered a shared memory entry; prior bootstrap did not recognize this Git worktree (fixed here with Git common-dir source-checkout discovery) | LIVE_SIMULATED |
| Cooperative ownership transfer | Codex checkpoint `b98e044` + CHECKPOINT.json; sha256 of calc.py verified by Copilot, then Copilot continued `mul` on `copilot-part2` (`06e9a79`); Codex independently confirmed add unchanged and hash match | LIVE_SIMULATED |
| Continuity from verifiable checkpoint | same as above, 2/2 tests | LIVE_SIMULATED |
| Controlled interruption | Codex stopped mid-run after 1 of 3 commits (`139ed1f`); tree clean, fsck clean, no further commits | LIVE_SIMULATED |
| Isolated recovery | `copilot-recover` worktree from `codex-int`, finished div (`a2e0b13`); original branch untouched | LIVE_SIMULATED |
| Independent cross-provider review | Codex reviewed PR #7; findings fixed/recorded above | LIVE_SIMULATED |
No capability is LIVE_REAL (synthetic repos only). Provider token counts were unavailable. Human interventions in the recorded drill: none. Failures: none unplanned; the interruption was a planned test, not a provider outage.

## Release Candidate notes (for human approval; nothing published)
Scope: PR #7 branch `codex/jarvis-integration-candidate` (contains integrated work from PRs #4, #5 and #6). The provider fixture has been replaced with synthetic, sanitized records. Approval, merge order, publication, installation and any Sinali pilot remain outside this change.
