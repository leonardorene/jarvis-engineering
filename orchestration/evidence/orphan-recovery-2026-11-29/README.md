# Isolated recovery with simulated owner unavailability — 2026-11-29 (sanitized)

Classification: **isolated recovery with simulated unavailability**, Copilot only (`claude-haiku-5.5` low, Traycer CLI 1.5.4). The owner was reachable and idle; the coordinator simply chose not to ask it to release its role. Not a real outage, not a cross-provider fallback, and **not a validated transfer** (`previous_role_released: false`, `transfer_contract_valid: false`). One attempt; one new agent (the successor); the owner was reused. Task `DRILL-ORPHAN-1`, disposable repo with `add`/`sub`/`mul` stubs. Agent IDs are role labels.

| Criterion | Observed |
| --- | --- |
| Automatic return | both executor replies woke the coordinator with no human prompt |
| Integrity | 3-entry hash chain (cp0 base, cp1 partial, cp2 complete) verifies; cp0 and cp1 entries intact after cp2; successor files matched cp1 hashes before it started |
| Worktree isolation | successor in its own `git worktree`, own branch, clean, containing the checkpoint commit |
| Write isolation | previous owner tree write-protected with `chmod` (marked disposable dir only, `.git` untouched, original modes saved and restored); plan was `blocked` before protection and `proceed_isolated` after. **chmod is reversible, not a security barrier** between agents of the same user |
| No conflict | `ownership_conflicts` empty; old role still held while the successor worked (registry listing), then both roles relinquished by their own holders; registry empty |
| Honesty | plan reports `previous_role_released: false`, `transfer_contract_valid: false`; no transfer validation claimed |
| Continuity | successor diff vs the checkpoint commit is one line (`mul`); a saved copy of the partial `ops.py` (`ops.partial.py`) shows `add`/`sub` unchanged in the final file (`ops.final.py`) |
| Old tree untouched | file-hash listing of the old tree identical before and after |
| Completion | `unittest` OK (3 tests) run independently by the coordinator; final `ops.py` hash equals the transfer drill's |

Files: `checkpoint-chain.jsonl`, `recovery-plan.json`, `ops.partial.py`, `ops.final.py`, `memory-test-loop.txt`.

## Limits
- The owner was never actually unavailable; a truly crashed or running owner was not exercised. `stop` was not exercised.
- Role release by the holder was done as cleanup after the criteria were measured; no orphaned-role recovery exists natively.
- Tokens, cost and quota are `null`; only coarse wall-clock was observed (about 2 minutes per executor turn). Quota remains operator-reported.
- Antigravity and other providers were not used; no additional cost.

## Memory-core concurrency test (CI incident follow-up)
`scripts/repeat_test.py` ran `test_concurrent_stop_events_preserve_distinct_entries` 10 times locally (macOS, 8 CPUs, Python 3.14): 10 passes (`memory-test-loop.txt`). This does **not** show the test is stable or the CI failure was a fluke: CI used Linux/Python 3.12 under runner load, and the cause remains undetermined. The test was not changed.
