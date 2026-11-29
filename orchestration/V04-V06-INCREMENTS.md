# Jarvis v0.4/v0.6 capability increments (branch `codex/jarvis-v0.4-resilience`)

Status: **offline-validated helpers, plus one live drill with simulated owner unavailability**. Branched from the v0.3.0 release candidate (`codex/jarvis-v0.3-contracts`, PR #2); nothing here is merged, released or globally activated. No new orchestrator, daemon, database or paid infrastructure: stdlib Python, existing contracts, Memory CLI, Git worktrees and native Traycer commands. Incremental cost stays R$ 0 with an operational reserve.

| Increment | Delivered | Entry point | Test |
| --- | --- | --- | --- |
| 1. Resilience | hash-chained incremental checkpoints; worktree isolation check; ownership conflict check (same role, scope or worktree, different agent); orphan recovery plan | `resilience.py` | `tests/test_resilience.py` |
| 2. Provider intelligence | `provider` contract with origin per fact (`telemetry_fresh`, `telemetry_cached`, `operator_observed`, `unknown`); modes normal / degraded / conservation / suspended; deterministic selection; 20% reserve; `auto_enabled: false` is never auto-routed | `providers.py`, `contracts/provider*.json`, `examples/providers-2026-11-29.json` | `tests/test_providers.py` |
| 3. Economy | bootstrap budget by complexity; progressive search stages; lowest sufficient model; tokens/time per accepted delivery, `null` when unmeasured | `economy.py`, `contracts/economy-policy.json` | `tests/test_economy.py` |

## Rules that matter
- **Roles are signals, not locks.** `ownership_conflicts` is advisory; it cannot stop a running agent from writing.
- **Orphan recovery never validates a transfer.** If the holder is unavailable and still holds its role, `recovery_plan` returns `blocked` or `proceed_isolated` with `previous_role_released: false` and `transfer_contract_valid: false`. `proceed_isolated` requires a verified successor worktree (own git dir and branch, clean, containing the checkpoint commit, not overlapping the old path). Old-owner output is reconciled only after review.
- **Checkpoint integrity** proves the chain and the latest file hashes have not changed since the checkpoint. It does not prove an agent stopped writing.
- **Operator observations are not telemetry.** Conservation mode admits only with per-task operator authorization (`--operator-authorized`). Stale telemetry downgrades to cached and is not accepted automatically.
- **Mode logic** (from `contracts/provider-policy.json`): normal = 2+ providers eligible on fresh telemetry; degraded = 1; conservation = none, but some usable on operator observation; suspended = operator flag or nothing usable.

## Independent review corrections (2026-11-29)
- `transfer_contract_valid` is true only when `validate_handoff` accepts the supplied previous/current execution and transfer record; an absent role alone yields `blocked`.
- Recovery verifies the recovered workspace's file hashes against the latest checkpoint before any continuation.
- `worktree_isolated` (own git dir, branch, clean, contains checkpoint commit) is reported separately from `write_permission_isolated` (previous owner tree not writable by this user, OS permission bits only). `proceed_isolated` needs both; otherwise `blocked`. Other accounts, root and agents under another user are not covered.
- Manual observations require `valid_until`; expired or open-ended ones count as `unknown`.
- Delivery report separates `accepted` (execution complete) from `measured` (valid metrics with tokens). Missing telemetry never un-accepts a delivery; averages use measured deliveries only. Delegations are reported as delegations, never as attempts.

## Pre-drill hardening
- **Task/owner binding:** `recovery_plan` blocks when the checkpoint chain, previous and current execution records, transfer record and holder do not all name the same task and previous owner. A valid record from another task cannot authorize a transfer.
- **chmod is reversible protection, not a security barrier.** An agent running as the same user can chmod the tree back. It only prevents accidental writes and makes a deliberate one visible. `protect_tree`/`restore_tree` refuse any directory without a `.jarvis-drill` marker file, record the original modes and restore them; `.git` is left untouched.
- **Partial work preservation:** `partial_preserved` checks every non-blank line of a saved copy of the partial file survives unchanged and in order in the final file. A saved copy is the evidence; without it preservation is unproven.

## CI incident (inconclusive)
Run 46300274188, attempt 1, commit `ae66974`: `test_concurrent_stop_events_preserve_distinct_entries` (memory-core) failed with `TimeoutError: timed out waiting for Jarvis memory lock`. Attempt 2 on the same commit passed. `memory-core` was not changed on this branch. Cause **not determined** (possible lock contention or runner load, unproven). Bounded diagnostics (10 runs on macOS/Python 3.14 and 10 in a Linux/Python 3.12 container with 2 CPUs) all passed; inconclusive, not reproduced. See `evidence/ci-incident-memory-core/README.md`. The test was not disabled or weakened. Open: reproduce locally in a loop and inspect the lock timeout before judging flakiness.

## Orphan-recovery drill (executed 2026-11-29)
Passed as an **isolated recovery with simulated unavailability** (same provider, not a transfer): see `evidence/orphan-recovery-2026-11-29/README.md`. Still not demonstrated: a truly unavailable owner, `agent stop`, cross-provider fallback.

## Not demonstrated
Demonstrated once with real Copilot agents (simulated unavailability only, see the drill section above). Not demonstrated: a real unavailable or crashed owner, `agent stop`, cross-provider fallback, and token/cost telemetry (Traycer reports percentages only; Copilot reports nothing). Antigravity stays `auto_enabled: false` until Google and Traycer answer.

## Usage
```
python3 orchestration/resilience.py append chain.jsonl --task ID --root DIR --git-head SHA file...
python3 orchestration/resilience.py verify chain.jsonl --root DIR
python3 orchestration/resilience.py isolation WORKTREE --base SHA --old OLD_PATH
python3 orchestration/providers.py registry.json --complexity low [--operator-authorized] [--suspend]
python3 orchestration/economy.py context low
python3 orchestration/economy.py report execution.json:metrics.json
python3 orchestration/validate.py provider record.json
```

## Remaining v0.4.0 blockers (2026-11-29)
Open, none resolved by this branch:
1. **Real unavailability not exercised:** a crashed, hung or still-writing owner; the drill simulated it with an idle, reachable owner.
2. **`agent stop` / `--cascade` not exercised** in any drill.
3. **No native orphaned-role recovery** in Traycer CLI 1.5.4 (only the holder can relinquish); `chmod` write protection is reversible and does not bind agents of the same user.
4. **Cross-provider fallback never run.** Codex (5h window, resets 2026-11-29T20:42Z) and Claude (weekly window, resets 2026-11-30T06:59Z) were at their limits at last read; Antigravity stays disabled pending Google/Traycer replies.
5. **Metrics unmeasured:** tokens, cost and quota telemetry for Copilot are `null`; the 319/1500 AIC figure is operator-reported.
6. **memory-core CI incident undetermined:** not reproduced in 20 bounded local runs (see `evidence/ci-incident-memory-core/`).
7. **Review and merge pending:** PR #3 is ready for review against `codex/jarvis-v0.3-contracts`, which is itself unmerged (PR #2). v0.5.0 work happens in another session and is not touched here.
