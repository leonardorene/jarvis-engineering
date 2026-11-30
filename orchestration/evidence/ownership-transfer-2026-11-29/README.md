# Same-provider ownership transfer drill — 2026-11-29 (sanitized)

Classification: **controlled ownership transfer within one provider** (Copilot to Copilot, `claude-haiku-5.5` low, Traycer 1.5.4). The transfer reason `execution_failure` is **simulated**. This is not an automatic fallback between providers; no provider was unavailable or exhausted. One attempt, one new agent (the successor); the original executor was reused from the return drills. Synthetic repo with `add`, `sub`, `mul` stubs and three `unittest` cases, base commit `57b14d2`. Agent IDs are role labels here.

| Step | Observed |
| --- | --- |
| Checkpoint 0 | execution record validated before delegation |
| Part 1 | original executor claimed role `xfer-executor`, implemented `add`/`sub`, replied; the coordinator resumed with no human prompt; independent check: only `mul` failing |
| Checkpoint 1 | partial-work record validated (hash of `ops.py` recorded) |
| Old executor status | idle at checkpoint time; **`stop` was not exercised** |
| Role release | coordinator `relinquish` was **refused** ("held by another of your agents"); the holder released it on request; registry and CLI listing then showed no roles |
| Successor | created with native CLI `--cwd`, claimed the role, read the existing `ops.py`, implemented only `mul`, replied unprompted |
| Independent check | diff shows only the three implemented operations; `ops.py` hash matches the report; `unittest` OK |
| Validators | `execution`, `fallback`, `handoff --transfer` all exit 0 (reproduced by `test_evidence_records_validate`) |

Files: `checkpoint0.json`, `checkpoint1-partial.json`, `handoff-result.json`, `transfer.json`.

## Limits and findings
- **Roles are responsibility signals, not exclusive locks.** Only the holding agent can release its role; a coordinator cannot. An executor's own report of the registry was stale once, so confirm in the registry or `agent role list`.
- **Orphaned roles:** `traycer agent role` has `claim`, `list` (live agents only) and `relinquish --claim-id` for the holder. No force-release, reassign or orphan-recovery option was found in the 1.5.4 help. No mechanism was implemented. If an owner is unavailable, record the situation, continue under a differently named role and treat the old claim as stale.
- **Byte-for-byte preservation of the partial work was not proven.** No copy of the partial file was kept; the successor's report and the final diff show no rewrite, but equality of the partial text is not demonstrated.
- `stop` and `--cascade` were not exercised.
- Tokens, cost and quota are `null`. Latency is wall-clock only (about one minute per turn). Provider token and quota use were not measured and are not included in this evidence.
- Antigravity was not used; no additional cost.
