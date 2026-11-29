# v0.3.0 release plan and acceptance

This branch is a review candidate. It does not activate anything in the operational installation.

| Stage | Acceptance | Current evidence | Status |
| --- | --- | --- | --- |
| Audit | Identify reusable Jarvis and native Traycer surfaces | v0.2.0 source and installed Traycer 1.5.4 CLI help; owner-reported live capabilities kept distinct | Done for design |
| v0.2.1 installer | Preserve existing hook metadata and skip identical writes | Isolated temporary-home upgrade, reinstall, rollback tests | Simulated pass |
| v0.3.0 contracts | Handoff, routing with quota, lifecycle, gates, metrics and fallback documented | JSON schemas, deterministic validator, fixture tests | Implemented offline |
| Cost policy | Spend, provider, attempts, rework, context and evidence gates | `cost.schema.json`, `validate.py cost`, negative tests | Implemented offline |
| Repository gates | Preserve 22 Memory Core tests and 11 harness cases; run contract tests | Local commands and CI workflow | Local pass; CI pending branch publication |
| Native return | Delegate with reply thread; coordinator resumes after verified result | Two live drills 2026-11-29: automatic return observed twice; run 1 task failed (`folderless`, hypothesis only), run 2 passed with `--cwd` and independent verification; `evidence/return-drill-2026-11-29/` | Demonstrated (2 samples, Copilot only); tokens/cost/latency `null` |
| Native fallback | Stop, checkpoint, transfer owner, resume on new model | Same-provider ownership transfer drill passed (simulated reason; `evidence/ownership-transfer-2026-11-29/`); `stop` not exercised; runbook `RUNBOOK-TRANSFER.md` | Cross-provider fallback not run; same-provider transfer demonstrated once |
| Operational activation | Review candidate, choose isolated window, verify active agents unaffected | No activation performed | Pending owner decision |

Before a v0.2.1 tag: review the installer diff, run offline CI on a branch, test dry-run and upgrade against a sanitized copy of the intended provider configuration, and publish the release separately. Before a v0.3.0 tag: review schemas and policy, run offline CI, then conduct a controlled native return/fallback drill outside active Sinali work if live capability claims are required. Do not infer completion of those drills from the fixture tests. Any installation into an operational home is a separate action and is excluded from this branch's development scope.

The branches are stacked: `codex/jarvis-v0.2.1-installer` targets `main`; `codex/jarvis-v0.3-contracts` targets the v0.2.1 branch. Merge/release v0.2.1 first only after review, then retarget the v0.3 PR to `main` and review its contract-only diff. No merge, tag, release or operational activation is part of preparing these PRs.

## Recovery evidence (manual coordinator fallback)

After the Codex rate-limit interruption, the coordinator recovered from branch state: 7 modified and 3 untracked files were preserved (nothing discarded or restarted), the 12 existing contract tests passed, and the interrupted work was completed with `contracts/cost-policy.json` plus a deterministic test. Difficulty: no handoff record existed, so state was inferred from git; the Knowledge Log and Linear SPT-94 (PR #104, merge 80c6bc1b, Done) are external and were not re-verified here. No rework of Codex output was needed. Capability status: *demonstrated* — offline contracts and tests; *reported* — SPT-94 delegation, review and PR #104 integration; *simulated* — fallback fixtures; *unproven* — native return and live fallback drills. No cost, token or quota figures were measured.

Follow-up: the cost record validator and negative tests were added after `002494f`, and the recovery was written to the Jarvis Orchestrator Knowledge Log through the canonical Memory CLI after scope and duplicate checks.

Hardening follow-up: coordinator transfer with observed authorization, fallback attempts bound to the cost policy, record-vs-enforcement wording, conservative unknown-quota policy (Traycer quota reliability unverified) and legacy-backup rollback (fixed on the v0.2.1 branch, merged into v0.3).

## Return drill evidence (2026-11-29)

Demonstrated: native `send --expect-reply` resumed the coordinator without a human prompt in 2/2 drills; a cwd-bound executor completed a synthetic fix that the coordinator independently verified (diff, sha256, unittest, `validate.py execution` and `handoff`). Not demonstrated: fallback between providers, Codex/Claude executors, token/cost/latency measurement, role claim/release, and why run 1 failed. Quota (319/1500 AIC) is operator-reported only. The drills ran outside Sinali work and changed no global configuration.

## Ownership transfer evidence (2026-11-29)

Demonstrated once: controlled transfer within Copilot (original executor to a cwd-bound successor), automatic return again observed, successor resumed from the checkpoint and completed the task, coordinator verified independently, `execution`/`fallback`/`handoff --transfer` validators passed. Not demonstrated: cross-provider fallback, `agent stop` mid-turn, byte-for-byte preservation of partial work, orphaned-role recovery (no native mechanism found), real outage or quota exhaustion. Only the role holder can release a claim. Tokens, cost and quota stay `null`.
