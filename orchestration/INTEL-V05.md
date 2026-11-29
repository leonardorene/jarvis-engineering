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

CLI: `python3 orchestration/jarvis_intel.py snapshot --linear export.json [--prs REPO=FILE] [--gh-repo OWNER/NAME ...] [--gh-limit N] [--executions F] > snap.json`, then `analyze snap.json [--context C] [--providers P] [--benefit B] [--format json|text]`.

## Rules
- Truncated descriptions mean *unknown*: issue is blocked (`description_truncated`), not "needs refinement".
- Unknown authorization, workspace or gate availability blocks.
- **Ownership**: `claims=None` (unknown) blocks with `ownership_unknown`; an explicit `[]` is a confirmed absence of conflicts.
- **Scope conflicts** with still-active issues (started, open PR or claimed) always block, even when an explicit dependency orders them (`ordered_by_dependency` is reported).
- **Transitive blockers**: tasks behind a cycle, unresolved or canceled dependency are blocked with the path (`blocked_by_cycle`, `blocked_by_unresolved_dependency`, `blocked_by_canceled_dependency`).
- Unknown CI is not success; "Done" needs a merged PR with CI success or a complete execution record.
- **Reconciliation evidence states**: `not_collected` (source never queried; low-severity `evidence_not_collected`), `absent_after_query` (queried, nothing found), `contradictory` (`evidence_contradictory`, high). `done_without_evidence` needs both GitHub and execution sources queried and is never a reason to reopen by itself. A repo whose PR list hits `--gh-limit` is recorded as truncated and counts as not collected.
- **Risk is a heuristic** (keyword based): output carries `basis` (`heuristic`/`explicit`) and `human_review` (`none`/`recommended`/`required`). Labels `risk:<level>` and `gate:<name>` add requirements; they may raise but never lower the heuristic level (a lower label forces review).
- Economy may shrink context, never required spec gates.
- Antigravity is never auto-routed.

## Validation
Sanitized `SNL-n` fixtures in `intel/fixtures/` (Sinali-like scenario with a cycle, hypothesis, scope conflict, orphan PR). Tests: `tests/test_intel_*.py` (positive and negative). Run `python3 -m unittest discover -s orchestration/tests`.

## Real-backlog demo (read-only)
Sinali Linear team `SPT` was read through the agent-side Linear MCP (31 active issues with full descriptions and relations + 4 completed dependencies) and four Sinali GitHub repos were read with `gh pr list` (Core, Payment, Support, Frontend; `--gh-limit 500`, none truncated). Exports are kept locally and **not committed** (titles/content are private). No authorization, workspace or claims context was supplied, so nothing is eligible. Aggregate result:

- readiness: ready=0, in_progress=14, needs_refinement=17 (all `no_scope`: specs declare no Scope/Repos), closed=4
- graph: no cycles, no scope conflicts; 46 unconfirmed dependency hypotheses (text mentions, never blocking)
- reconciliation: merged_pr_issue_open=37, pr_unknown_issue=64, pending_tests=18, started_without_trace=4
- execution records: none found locally; the source was recorded as queried-and-empty, so absence is reported as `absent_after_query`
- Not-ready results are conservative: authorization and workspace were not invented. No external state was changed and no implementation started.

## Blockers and observations
- **No live Linear adapter**: Linear access exists only through agent-side MCP; Python code holds no credential, so input is an exported JSON. A live adapter needs a credential and explicit authorization.
- **Traycer tool limitation (observed)**: the `create` and `edit` tools were refused ("already authorized… second time"); with user authorization, files in this worktree were written through Bash.
- **v0.4 not tagged/merged**: v0.5 branches from the v0.4 branch head (PR #3); the PR base is that branch.
- No local execution records exist for Sinali; CI status mapping from `statusCheckRollup` is exercised only on the real PR list.
