# Jarvis road to v1.0 — consolidated report

Branch `jarvis/jarvis-engineering-amber-wolf` (stacked on `codex/jarvis-v0.4-resilience`, PR #3). PRs #2 and #3 untouched; the v0.5 session (`codex/jarvis-v0.5-engineering-intelligence`) was not touched or duplicated. Nothing merged, released, deployed or activated. Incremental cost R$ 0.

Statuses: PLANNED / IMPLEMENTED / OFFLINE_VALIDATED / LIVE_SIMULATED / LIVE_REAL / BLOCKED. Nothing here is LIVE_REAL.

## Capabilities
| Version | Capability | Module | Status |
| --- | --- | --- | --- |
| 0.6 | Model capability registry (unknown stays null) | `efficiency.py`, `contracts/model-capabilities.json` | OFFLINE_VALIDATED |
| 0.6 | Usage ledger by task/agent/model/provider | `efficiency.py` | OFFLINE_VALIDATED |
| 0.6 | Budget planner with 20% reserve; quota projection (>=3 fresh samples) | `efficiency.py`, `contracts/efficiency-policy.json` | OFFLINE_VALIDATED |
| 0.6 | Context optimizer (progressive recall) | `economy.py` (existing) | OFFLINE_VALIDATED |
| 0.6 | Reuse and parallelism advisors; model comparison; excess-context/rework/intervention flags | `efficiency.py` | OFFLINE_VALIDATED |
| 0.7 | Fact/hypothesis/decision separation, retrieval, duplicate/contradiction/obsolete detection, patterns, strategies, model efficacy, proposals, feedback loop, traceability | `knowledge.py` | OFFLINE_VALIDATED |
| 0.8 | Blocked/dependency/divergence/regression/release-readiness/next-mission/health, alert de-duplication (read-only) | `proactive.py` | OFFLINE_VALIDATED (snapshot input only; no Linear/GitHub fetch) |
| 0.9 | Unified CLI, events, mission state, routing history, doctor, compat, smoke, install/upgrade/rollback | `jarvis.py` | OFFLINE_VALIDATED (install tested in temp dirs only) |
| 1.0 | Offline end-to-end harness, 12 stages | `e2e.py` | OFFLINE_VALIDATED (stand-in executor) |
| 0.3/0.4 | Native return, same-provider transfer, isolated recovery drill | existing evidence | LIVE_SIMULATED / demonstrated once (Copilot only) |
| 0.3/0.4 | Cross-provider delegation, return, shared-memory recovery, checkpoint transfer across providers, independent cross-provider review | — | BLOCKED (no provider other than Copilot available) |
| 1.0 | Live synthetic mission with multiple providers; real-project validation | — | BLOCKED / PLANNED (needs Codex or Claude; real projects need authorization) |

## Provider availability (read-only telemetry, 2026-11-29 ~16:46 -03:00)
| Provider | Observation | Origin | Decision |
| --- | --- | --- | --- |
| Codex (plus) | 5h window 100% used, resets 1795984964 epoch ms (~57 min after read); weekly 31% | telemetry, fresh | not admitted; recheck after reset, once |
| Claude (pro) | weekly window 100% used, resets 1796022000035 epoch ms (~11 h); extra usage disabled | telemetry, fresh | not admitted; no overage |
| Copilot | rate limits unsupported by Traycer; quota unknown (319/1500 AIC operator-reported earlier, stale) | unknown/operator | working under standing authorization; quota not treated as measured |
| Antigravity | `auto_enabled: false` | policy | not routed |

## Routing decisions
No delegation made. Reason: Copilot-only available and the work was a single-owner sequence of small modules with disjoint files, so a coordinator-owned implementation was cheapest. One proportional independent review by a read-only Copilot `code-review` agent (same provider as the executor, so not a cross-provider review).

## Evidence
`python3 -m unittest discover -s orchestration/tests -p "test_*.py"` — 75 tests pass locally; `python3 orchestration/jarvis.py smoke` and `python3 orchestration/e2e.py` pass. Consumption: tokens/cost for this session are not measured (Traycer reports none for Copilot).

## Review corrections applied
Independent review (same-provider, read-only) found and this commit fixed: rollback without integrity check, unvalidated version string and permanent block after a crashed install; registry facts without evidence (placeholder model removed); alert de-duplication hiding recurring alerts; naive timestamps crashing obsolescence checks. 75 tests pass.

## Human interventions
None during this run.

## Blocked / pending
1. Cross-provider validations await Codex (after its 5h reset) or Claude (weekly reset). Checkpoint: re-read Codex telemetry once after the reset; admit only through `providers.select` with fresh telemetry and the 20% reserve.
2. v0.5 contracts not consumed: stabilization happens in the other session; `proactive.py` takes a plain snapshot and can adopt them later.
3. Live Linear/GitHub snapshot export for `proactive.py` (read-only) not wired.
4. Real-project validation and v1.0 publication require operator authorization.

## Limitations observed
- Capability registry entries are `reported`/`observed` by hand; no automatic telemetry source exists for Copilot.
- Lexical duplicate/contradiction detection needs `subject`/`value` fields for contradictions; free text is not compared.
