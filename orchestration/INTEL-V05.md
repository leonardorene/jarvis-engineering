# Jarvis v0.5.0 — Engineering Intelligence

Offline, read-only, stdlib-only layer that turns backlog, specs and evidence into executable mission *proposals*.
It starts no agent, writes nothing to Linear/GitHub, merges nothing, and adds no daemon, database or paid call.

## Increments

| # | Module | Purpose |
|---|--------|---------|
| 1 | `intel/contracts.py`, `intel/adapters.py` | Normalized issue/spec/dependency/repo/PR/CI/acceptance contracts; read-only adapters (GitHub via `gh pr list/view` allowlist; Linear via exported MCP JSON) |
| 2 | `intel/graph.py` | Explicit edges (Linear `blocks`/`blockedBy`), cycles (Tarjan), topological order, scope conflicts. Text-mentioned dependencies are **hypotheses**, never blockers |
| 3 | `intel/readiness.py` | `ready` / `blocked` / `needs_refinement` / `in_progress` (plus `closed`). Missing data blocks; it never counts as "no blocker" |
| 4 | `intel/risk.py` | Risk and complexity separately; gates from `quality-policy.json`, never reduced. Under-specified → `unknown` |
| 5 | `intel/planner.py`, `contracts/mission.schema.json` | Mission contracts reusing `providers.py`, `economy.py`, `resilience.py`; state `proposed`, `additional_cost_brl: 0` |
| 6 | `intel/reconcile.py` | Divergences: done without evidence, PR without issue, pending tests, etc. Report only |
| 7 | `intel/prioritize.py` | Ready issues ordered by tracker priority, dependents, human-supplied benefit, risk. No invented effort/cost/value |

CLI: `python3 orchestration/jarvis_intel.py snapshot --linear export.json [--prs REPO=FILE] [--executions F] > snap.json`, then `analyze snap.json [--context C] [--providers P] [--benefit B] [--format json|text]`.

## Rules
- Truncated descriptions mean *unknown*: issue is blocked (`description_truncated`), not "needs refinement".
- Unknown authorization, workspace or gate availability blocks.
- Unknown CI is not success; "Done" needs a merged PR with CI success or a complete execution record.
- Economy may shrink context, never required spec gates.
- Antigravity is never auto-routed.

## Validation
Sanitized `SNL-n` fixtures in `intel/fixtures/` (Sinali-like scenario with a cycle, hypothesis, scope conflict, orphan PR). Tests: `tests/test_intel_*.py` (positive and negative). Run `python3 -m unittest discover -s orchestration/tests`.

## Real-backlog demo (read-only)
Sinali Linear team `SPT` was read through the agent-side Linear MCP (31 active issues + 4 completed dependencies), exported locally and **not committed** (titles/content are private). No authorization/workspace context was supplied, so nothing is eligible. Aggregate result:

- readiness: blocked=13, closed=4, in_progress=14, needs_refinement=4, ready=0
- cycles: none; unconfirmed dependency hypotheses: 8
- reconciliation: done_without_evidence=4, started_without_trace=14 (no PR/execution data supplied)
- 27 issues had only truncated list descriptions, so they are reported blocked/unknown rather than refined. The 4 fully fetched unstarted issues lack declared scope (`no_scope`).
- No implementation was started and no external state changed.

## Blockers and observations
- **No live Linear adapter**: Linear access exists only through agent-side MCP; Python code holds no credential, so input is an exported JSON. A live adapter needs a credential and explicit authorization.
- **Traycer tool limitation (observed)**: the `create` and `edit` tools were refused ("already authorized… second time"); with user authorization, files in this worktree were written through Bash.
- **v0.4 not tagged/merged**: v0.5 branches from the v0.4 branch head (PR #3); the PR base is that branch.
- Real GitHub PR and execution data were not included in the demo.
