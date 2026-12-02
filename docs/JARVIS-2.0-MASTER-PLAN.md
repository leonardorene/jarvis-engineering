# Jarvis 2.0 — Master Plan
Date: 2026-12-01. Status: integrated development plan, not operational acceptance.
Target: a single integrated release candidate for native validation; no intermediate local installations. Internal checkpoints are mandatory, not separate releases.

## Provenance and authority
- Stable v1.0.1: cc7180d415df21f5ff74af72bc784d48e346795d.
- Development starting point: 1486fa342e857cd4934d9cba68add0c4da4ec3d1 (J01, J02a, weekly policy offline).
- Immutable [transfer manifest](https://github.com/leonardorene/jarvis-engineering/blob/31d440c2db4db78c4d3d5399da7b8faf722e6924/BASELINE-MANIFEST.md) and [sources](https://github.com/leonardorene/jarvis-engineering/tree/31d440c2db4db78c4d3d5399da7b8faf722e6924/docs/v2-baseline) govern historical requirements and evidence. Import docs without replacing newer implementation.
- EC01 2f7bb2f is rejected; circuit remains open for the old mission. Approved redesign is a design decision, not permission to resume that mission. New offline implementation under this plan must explicitly record its authorization; do not replay old claims.
- J03a de53b7b accepted with reservations; 03b21e5 WIP. Recover isolated delta, review F1–F3; never blindly merge divergent provider policy.
- J01 contract accepted, R4 open. Copilot blocked until native unit and source verified. Weekly policy offline not activated. All prior test counts are historical.
- No changes to Sinali, Linear, production, main, release tags, live installation or old worktrees. No paid calls or extra spending without explicit authorization. Default incremental spend zero. No new daemon, services, database or queue without separate design justification and approval.

## Integrated work packages and dependencies
Each package must have a versioned requirement-to-test matrix, positive and negative controls, reviewed consumer integration, immutable SHA and actual test results. Accepted contract is not accepted runtime.
| WP | Scope | Depends on | Minimum gate |
|---|---|---|---|
| 00 | Import docs; baseline CI; inventory modules, entry points and overlapping changes | transfer | reproduce baseline; map gaps and conflicts |
| 01 | EC01 central authorization, journal replay, complete claim identity, single-use consumption, anchor/artifact verification, cumulative failures, selective invalidation, compatible migration | 00 | B1–B4 + EC1–4 regressions; cuts/races; uncertain effects reconcile, no exactly-once claim |
| 02 | J01/R4, J02a, weekly 95%, J02b logical reservations per account/window, budget lifecycle | 00; 01 ownership for J02b | native units, fresh real sample, separate short/weekly ceilings, same gate across paths, no overcommit, no reset on resume, closeout reserve |
| 03 | J03a F1–F3, J03b readiness and resource ownership | 00; 01 claim integration; 02 admission | actual discovered/executed IDs, no forged/duplicate/vacuous proof; noninteractive auth, disk peak, fixture and target readiness; exact resource allowlist and owner, create fail-closed |
| 04 | Execution safety, process containment, safe report writing, recovery classification | 01,02,03 | forbidden destination cannot be reached via supported execution path; no bypass authorization; containment of descendants including escape or fail-closed; switch restoration only after proven quiescence; ambiguous effects reconcile |
| 05 | J04, P3/P4 quality and compatibility | 03,04 | contract→invariant→consumer→behavioral test→mutation→evidence; SHA/build/env freshness; mixed versions, rollback, product matrix; independent review |
| 06 | J05 lifecycle and routing | 01,02,04,05 | actual consumer uses admit/consume/reconcile, legal transitions, handoff and review independence; stop and bounded retry; no snapshot-derived authority |
| 07 | P1/P2/P6 planning and adaptive team selection | 03,05,06 | criterion DAG, partial blocker isolation, resource conflict and serial default; no new agent without proof of need and capacity |
| 08 | P7 memory and evidence, J06 incident register | 05,06 | stable IDs, dedupe, evidence-based resolution, contradictions retained, scoped context bootstrap, privacy, no speculative auto-policy change |
| 09 | Efficiency telemetry and attribution | 02,06,08 | cached/uncached input, output, time, API-equivalent vs actual spend, missing data, shared aggregate not attributed; pre/post comparable windows |
| 10 | Integrated runtime, scheduled continuation and release engineering | 01–09 | all relevant consumers enforce gates; old-reader compatibility; installer idempotency, rollback, synthetic end-to-end, CI matrix |
| 11 | Native canary and operational pilots | 10 + owner authorization | actual Traycer/provider/hook/launchd/Obsidian observation; WIP, finance and mobile pilots where authorized; isolated nonproduction, no duplicate effect; metrics and independent acceptance |

WP numbers are planning identifiers, not replacement epics. Preserve original P1–P7, EC1–EC6, G-BI/G-RM/G-QI/G-TP and J01–J06 traceability. v1.1/1.2/1.3 become internal checkpoints only. Detailed DAG to be refined against actual code.

## Policy and new incident regressions
- Weekly percent: normal <80, economy [80,90), bounded complete plan [90,95), no new work >=95; 5% standard reserve, short windows and specific budgets remain independently binding. Unknown units/identity/freshness defer. No invented short-to-weekly conversion. Do not start at a boundary merely because a displayed rounded value fits.
- Shared account: logical reservations under one serialized authority, lag and closing reserve, orphan reservations remain held until reconciliation. Parallel agents are not free capacity.
- SPT-95 accidental shell substitution and contact with prohibited 5432: safe literal artifact writing; exact environment and resource binding. Historical impact unknown. Sanitized references are design inputs only, not executable operational fixtures.
- Ownership incident: failed create must not run comment/migrate; pre-existing resource never adopted implicitly; immutable prior evidence; restored metadata is not restored schema.
- Process incident: direct child exit is insufficient; escaped sessions and uncertain termination block restoration/next work, require supported containment or defer.
- Recovery incident: wrong cwd or truncated output is recoverable only when trusted evidence proves no side effect and budget/ownership/guards remain valid. Recover evidence without rerun when possible. At most one causal retry per round, not a blanket exception for all nonzero exits, syntax errors or authentication failures. Security violation suspends immediately; uncertain effect reconciles. Preserve circuit history and do not reset budget.
- Telemetry source and actual cost remain distinct; no claim that aggregate quota delta equals agent consumption or API-equivalent dollars equal actual spend.

## Delivery and test strategy
1. Audit inventory, baseline and imported branches. Preserve immutable reference SHAs, use targeted integration of accepted changes and reimplement rejected behavior against approved oracles. Keep docs and source provenance intact.
2. Develop on jarvis/v2-development or isolated topic branches, version each coherent increment, run tests/contract check/smoke/diff check and targeted mutations per checkpoint. No installation between checkpoints. Use GitHub CI and isolated fixtures; no real credentials required for offline tests.
3. Integrate all consumers before declaring the package complete. Required native probes are BLOCKED/NOT RUN until observed, not mocked into PASS. Independent review for critical authority, isolation and financial-facing paths.
4. Publish a candidate only after all offline gates are green at the same revision and native limitations are explicit. Prepare manifest, checksums, installer, rollback, migration compatibility and consolidated native acceptance matrix. No merge or activation implicit in candidate creation.
5. One planned native validation window for candidate; failures may require a new candidate. First synthetic harmless mission, then native integration and separately authorized real pilots. SPT-95 is a candidate pilot, not automatically resumed. Preserve suspended checkpoints and unresolved incidents.

## Definition of done
All canonical requirements traceable and verified, no critical open safety or authority defects, no unsupported path can grant execution, no stale or synthetic evidence masquerades as native proof, cumulative budget and closing margin enforced, independent review and CI for candidate SHA, compatible install/rollback, actual native canary and authorized end-to-end pilot with recorded metrics. Offline completion is RC readiness, not operational v2.0 approval.

## Immediate checkpoint
WP00 begins with comparing the published branches and inventorying real consumers. At plan creation no code has been changed or test suite rerun; implementation authorization and runtime acceptance are distinct. Stable main and suspended missions remain untouched.
