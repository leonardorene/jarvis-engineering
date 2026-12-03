# CP019 candidate — offline root authority handoff

> **SUPERSEDED BASELINE — DO NOT MERGE OR RELEASE.** This candidate was authored against the remotely available Jarvis 2.x CP018, not the canonical Jarvis 3.0 RC2. Preserve it solely as historical design/test reference. See [BASELINE-CORRECTION-3.0.md](BASELINE-CORRECTION-3.0.md) for the migration and acceptance plan. No checkpoint number in this branch is reserved for Jarvis 3.0.

Base: CP018, b3634225a49288c865e56bb6b5fb10ef8d507eff.
Mode: offline synthetic fixtures only. Native autonomous operation remains NO-GO.
This branch does not activate a daemon, launch a provider, modify a vault, or deploy Sinali.

## Why

- SPT-94: manual Codex-to-Copilot takeover after quota exhaustion proved continuity, not automation.
- SPT-81: four generations, only the fourth locally accepted; 718 passing tests, two preexisting failures. The reported 27 lessons are not 27 validated capabilities. The final audit had incomplete Root telemetry and unproven attribution of shared account deltas.
- SPT-91: quota exhaustion and Chromium environment failures interrupted an incomplete validation journey.
- CP016: file integrity did not establish operational behavior.
- CP018: pinned role identities and bound review evidence already exist. Reuse the journal, authority, budget and proof contracts rather than building a second dispatcher.

## Candidate behavior

An explicitly opted-in immutable plan lists the initial root and a different-provider fallback, distinct from executor and reviewer identities. Only Claude and Codex native percent-window contracts are supported; Copilot is not assumed equivalent. The existing authority transaction projects the sole root and monotonic epoch from the same journal, checks fresh trusted fixture observations bound to the exact journal tip, activity state and checkpoint, requires independent evidence of old-root fencing and child quiescence, verifies checkpoint bytes and candidate native capacity against both windows and outstanding holds, checks cumulative historical reservations, then records a synthetic root rotation. No claim or budget is erased. Existing operations verify controller identity and epoch for opted-in plans. Prior plans retain their previous offline behavior.

The rotation is an identity transition, not a budget hold or permission to spend. The root budget is not yet reserved/settled as a native dispatch, and fencing/quiescence is asserted by a trusted fixture, not proved by a native runner. If rotation is refused, no replacement is installed; a durable revocation/suspension lifecycle independent of the old root is still required. Root provider/account identity must be attested natively on every operation. No automatic purchasing or fallback into an unverified provider.

## Regression scenarios

- Preserve active claim and its unique start across transfer; reject old root or wrong epoch.
- One rotation under concurrent requests; replay is not a second transfer.
- Reject stale/unbound observation, unverified fencing, unknown authorization, security failure, mission-budget exhaustion disguised as provider failure, high quota, checkpoint drift, role collisions, or a stopped mission.
- Legacy plans remain compatible.
- CI and native E2E status must be reported independently; tests in source do not prove they ran.

## Feedback-to-capability backlog (not all 27 individual lessons recovered)

| Wave | Priority | Requirement | Acceptance evidence |
|---|---|---|---|
| 1 | P0 | External supervisor, durable revocation, root epoch and cross-provider recovery | CP019 offline candidate; native crash/kill/late reply and restart tests pending |
| 1 | P0 | Single dispatch authority; mandatory guard on CLI/runner paths | Direct bypass/descendant escape negative tests; no grant, no launch |
| 1 | P0 | Budget ledger incl. Root and review reserve; no overspend or reset replenishment | Native 5h/weekly snapshots, reservation/settlement; unknown units fail closed |
| 1 | P0 | Independent evidence and completed AC mapping | Existing CP018/quality gates plus adversarial partial-coverage and report-vs-proof tests |
| 2 | P1 | RCA before retry; bounded repair packet; review by delta | Reproducing failure, distinct repair evidence and mutation tests; no repeated full review without cause |
| 2 | P1 | Common telemetry and uncertainty | Input/output/cache tokens, durations, commands, dispatches, account identity; observed vs attributed vs estimated vs unknown |
| 2 | P1 | Adaptive estimates and review reserve | Calibrated ranges; pre/post samples within 60s; shared delta attribution unproven unless isolated |
| 2 | P1 | Environmental preflight and resource ownership | Chromium sandbox/ARM64 checks, disk/RAM, exclusive ownership; no disabled security for convenience |
| 3 | P1 | Learning traceability and retrieval | Each lesson linked to evidence, contract, implementation, counterexample and passing regression; no auto-close on note creation |
| 3 | P2 | Adaptive role selection and safe parallelism | Explicit capability equivalence, bounded concurrency, independent DAG branches and no duplicated effects |

Native release gate: supervisor process independent of any LLM, authenticated provider adapters, durable revocation and fencing, root accounting, grant consumption before external effects, child reconciliation, recovery replay, safe suspension if all providers unavailable, independent adversarial E2E and human release approval.
