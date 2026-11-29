# Memory integration contract (portable reference)

The user's Obsidian `Jarvis/AGENTS.md` is the authority. This document records the portable adapter contract and must not override the live vault policy.

For reusable decisions, learnings, blockers and handoffs, the agent emits one final `jarvis-memory:v1` marker when the subject matches a recognized workspace. Stop validates and writes the structured item to that project's `Knowledge Log.md`. For an unavailable Stop adapter or an explicit checkpoint, the CLI `write` command is a fallback after the destination project is verified. Never submit one item through both paths or edit Markdown directly to persist a new learning. `Project Memory.md` remains historical.

The current adapter maps `cwd` to an existing project directory; the marker does not select its own destination. An unmapped workspace does not write automatically. A subject outside the mapped project requires an explicit, verified destination or a response-only checkpoint. A future scope field requires a separately reviewed contract with tests for allowed projects, cross-project isolation, unknown scope rejection, deduplication, status preservation, queue compatibility and v1 markers. No scope-routing change is included here.

The bootstrap should expose a concise `search --cwd "$PWD" --budget 4000 "consulta"` example. Search results are historical context, not proof of current state or authorization. No vault contents, credentials, transcripts or production details belong in this repository.

## Concurrency and durability

- Queue items are flushed under a per-session lock (`queue-<session>.lock`) for every flush, including the global SessionStart flush. A busy lock leaves the item queued for the next flush; it is not a failure.
- An item leaves the queue only after `write_memory` returns, and `write_memory` returns (including the duplicate path) only after the Knowledge Log rename and the directory fsync. A failure at any step keeps the item pending; the retry takes the duplicate path and fsyncs again.
- CLI `write` is unchanged: a lock timeout exits 2 and nothing is claimed. With the opt-in `--queue-on-timeout`, the item is queued for the next flush and the command prints `{"written": false, "queued": true}` and exits 3. Queued is not written; the item is persisted by the next SessionStart or session flush.
- Lock timeouts (`LOCK_WAIT_SECONDS`) are intentionally unchanged.
