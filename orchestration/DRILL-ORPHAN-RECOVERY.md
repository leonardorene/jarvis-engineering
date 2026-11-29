# Drill: isolated recovery with a simulated orphaned owner (EXECUTED 2026-11-29)

Status: executed with real Copilot agents. The unavailability was **simulated** (the owner was reachable and idle; the coordinator chose not to ask it to release). A **real** unavailable owner (crashed, hung or still writing) was not exercised. Evidence: `evidence/orphan-recovery-2026-11-29/`. Plan retained as run. Run once, Copilot only, after authorization. Classification if run: controlled same-provider recovery with a **simulated** reason, not a real outage and not a cross-provider fallback.

## Setup (deterministic, /tmp, no spend beyond one Copilot haiku-low executor turn pair)
1. Disposable git repo `base` with `ops.py` stubs and 3 unittest cases (as in the transfer drill); commit; record `BASE`.
2. Owner executor (reuse an idle archived-then-unarchived one if suitable, else one new) works in `base` and claims role `recovery-exec`. After partial work (two ops), the coordinator writes checkpoint 1 with `resilience.py append` (files hashed, `--git-head BASE_OR_COMMIT`).
3. Simulated reason: the coordinator treats the owner as unreachable and **does not ask it to release**. Role remains held.

## Recovery
4. `git worktree add -b successor ../succ <checkpoint commit>`; the partial work must be committed first so the checkpoint commit contains it.
5. `chmod -R a-w` on `base` (not `.git` if reconciliation needs it), then verify `resilience.recovery_plan` returns `proceed_isolated`.
6. Successor (one new agent, `--cwd` the `succ` worktree) claims a differently named role, resumes from the checkpoint, implements the remaining op, runs unittest, replies automatically.

## Verifiable criteria (all must hold)
| Area | Criterion |
| --- | --- |
| Integrity | `resilience.py verify chain --root succ` passes before the successor starts; chain verifies after |
| Isolation | `resilience.py isolation succ --base COMMIT --old base` passes; `write_permission_isolated` true; old tree unchanged (hash listing before == after) |
| No conflict | `ownership_conflicts` over live claims is empty; old role still listed and **not** reported released |
| Honesty | plan has `previous_role_released: false` and `transfer_contract_valid: false`; no `handoff --transfer` validation is claimed |
| Continuity | successor diff touches only the remaining op; the checkpointed ops are byte-identical (hash match) |
| Completion | `python3 -m unittest` OK in `succ`, run independently by the coordinator |
| Return | coordinator wakes automatically on the reply (observed) |
| Metrics | wall-clock only; tokens, cost, quota `null` |

## Stop conditions
Any failed criterion, a refused write or permission prompt, or any need for a second new agent: stop, preserve evidence, do not retry. Not exercised and out of scope: `agent stop`, cross-provider fallback, Antigravity.
