# Memory integration contract (portable reference)

The user's Obsidian `Jarvis/AGENTS.md` is the authority. This document records the portable adapter contract and must not override the live vault policy.

For reusable decisions, learnings, blockers and handoffs, the agent emits one final `jarvis-memory:v1` marker when the subject matches a recognized workspace. Stop validates and writes the structured item to that project's `Knowledge Log.md`. For an unavailable Stop adapter or an explicit checkpoint, the CLI `write` command is a fallback after the destination project is verified. Never submit one item through both paths or edit Markdown directly to persist a new learning. `Project Memory.md` remains historical.

The current adapter maps `cwd` to an existing project directory; the marker does not select its own destination. An unmapped workspace does not write automatically. A subject outside the mapped project requires an explicit, verified destination or a response-only checkpoint. A future scope field requires a separately reviewed contract with tests for allowed projects, cross-project isolation, unknown scope rejection, deduplication, status preservation, queue compatibility and v1 markers. No scope-routing change is included here.

The bootstrap should expose a concise `search --cwd "$PWD" --budget 4000 "consulta"` example. Search results are historical context, not proof of current state or authorization. No vault contents, credentials, transcripts or production details belong in this repository.

## Concurrency and durability

- Queue items are flushed under a per-session lock (`queue-<session>.lock`) for every flush, including the global SessionStart flush. A busy lock leaves the item queued for the next flush; it is not a failure.
- An item leaves the queue only after `write_memory` returns, and `write_memory` returns (including the duplicate path) only after the Knowledge Log rename and the directory fsync. A failure at any step keeps the item pending; the retry takes the duplicate path and fsyncs again.
- CLI `write` is unchanged: a lock timeout exits 2 and nothing is claimed. With the opt-in `--queue-on-timeout`, the item is queued for the next flush and the command prints `{"written": false, "queued": true}` and exits 3. Queued is not written; the item is persisted by the next SessionStart or session flush.
- Timeout policy is split. Automatic hooks keep `LOCK_WAIT_SECONDS = 0.4` (they block the agent and already queue first). Explicit CLI `write` uses `CLI_LOCK_WAIT_SECONDS = 3.0` via `write_memory(..., lock_timeout=)`; the default parameter keeps existing callers on 0.4. Exit codes (0 written, 2 error/timeout, 3 queued with `--queue-on-timeout`) and durability guarantees are unchanged.

### Decision: why 3.0 s for the CLI
Writes serialize on one log lock, so N concurrent writers wait about N x (write time). Limited stress, real processes, artificial per-fsync latency, `--queue-on-timeout` on (macOS Python 3.14, 3 reps; Linux Python 3.12 in Docker, 2 reps; identical results):

| Writers | fsync latency | Duration | Written | Queued -> recovered by flush | Failed | Duplicates |
|---|---|---|---|---|---|---|
| 6 | 80 / 200 ms | 0.7 / 1.6 s | 6 | 0 | 0 | 0 |
| 24 | 20 / 80 ms | 0.8 / 2.3 s | 24 | 0 | 0 | 0 |
| 24 | 150 ms | ~3.5 s | 20-21 | 3-4, all recovered | 0 | 0 |

With 0.4 s, 6 writers already failed at ~80 ms fsync. 3.0 s covers 24 writers up to ~80 ms and 6 writers well past 200 ms; beyond that the timeout is reached and the queue path preserves every item. This is a limited sample on two machines with injected latency, not a proof of stability; 3.0 s is an initial value to revisit with real latency data. CI regression tests cover 6/12/24 writers at 20 ms, a real 3 s timeout with queue recovery, and the unchanged hook timeout.
