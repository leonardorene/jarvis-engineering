# EC-01 local implementation checkpoint

Date: 2026-12-01. Executor: Codex GPT-6 Luna Medium. No subagents.

## Baseline and isolation

- Baseline: tag `v1.0.1`, commit `cc7180d415df21f5ff74af72bc784d48e346795d`.
- Worktree: `/Users/leo/.traycer/worktrees/leonardorene__jarvis-engineering/jarvis-ec-01-execution-continuity`, branch `jarvis/ec-01-execution-continuity`.
- Implementation is based on the tag, not the spec worktree. The primary Jarvis checkout and Sinali worktrees were not modified.
- Schedule trigger delivered successfully once at 2026-12-01 02:47 BRT; the one-shot service, plist and launcher were removed by its EXIT cleanup. Fired marker and delivery result remain as schedule evidence under the user's Jarvis platform state directory.

## Implemented EC1–EC4 mechanisms

- Mission planner emits stable `AC-nnn` mappings and an explicit activity DAG. Readiness reuses `intel.graph.topological_order` and allows independent eligible work while propagating local blockers; any global stop or suspension removes all eligibility.
- Execution contract carries per-activity attempt/state/evidence, structured local/global blocker metadata, failure occurrences and references, acceptance status reason/review/time/waiver authorization, mission digest and checkpoint reference/digest.
- Existing checkpoint chain/recovery/ownership helpers remain the storage and recovery path. Continuity snapshots and claims use the existing `events.jsonl` and `events.lock`; there is no new store or service.
- A same-key claim replays idempotently; different concurrent claims serialize and defer. Claims require a fresh ownership observation and isolated worktree argument. Failed work admits one retry only with a new repair reference; uncertain effects are not automatically eligible.
- Failure records are retained and grouped by deterministic fingerprint/root cause, preserving occurrence, activity and criterion links.
- Traycer remains manual/native: inspect mission and current state, provide fresh claims/worktree observations, claim an eligible activity, and record a checkpointed snapshot. The change does not dispatch agents or stop processes.

## Local counterproofs

Synthetic, sanitized fixtures model the incident reports; they do not access Sinali worktrees, the Mac simulator, payment systems or historical source logs during this run.

- **EC1 / SPT-82:** separate Android build/signing-floor and Web browser blockers; Android descendant remains blocked; upstream diagnostic is already PASS; independent diagnostic remains eligible. Global stale-quota blocker yields no eligible work. The fixture uses the reported 9.89 GiB versus 10 GiB threshold as data, without launching a build.
- **EC2 / retry and aggregation:** repeated occurrences remain grouped without overwriting; independent root causes stay separate; initial attempt is admitted; retry without new repair evidence defers; one corrected retry is admitted; a further repeat opens the circuit. The helper and snapshots retain evidence references.
- **EC3 / Mac maintenance:** simulated active `simctl recordVideo`, ownership uncertainty and `build/`/`.dart_tool/` paths block cleanup and descendants; read-only inventory remains eligible; a temporary sentinel file is byte-identical after the decision. A controlled mutation that bypasses `can_claim` admits the conflicting claim and demonstrates the unsafe counterexample. No real cleanup or process operation was run.
- **EC4 / resume:** successful work stays out of the eligible set; uncertain effects do not replay; same-key resume returns the prior claim; two concurrent claims produce exactly one admission; changed mission digest and key collisions are rejected; existing checkpoint-chain tests detect tampering and broken chains; cycles and unknown dependencies are rejected.

## Evidence levels and result

- Code/schema/tests and the offline e2e/CLI harness demonstrate local implementation only.
- Native Traycer lifecycle integration was not exercised; no active-runtime task was suspended/resumed, no native claim registry was edited, and no operational pilot was run.
- Real incident replay against Sinali/macOS evidence was not repeated. Stripe E1 is outside EC-01 and was not touched.
- EC5 and EC6 remain NOT RUN and require separate operational authorization.

## Independent review corrections (2026-12-01)

The Claude review of `df6b4a0` identified F1–F5 as local corrections. This checkpoint records their implementation and evidence; it is not a second independent review.

- **F1/F2 — retry admission:** retries require a recorded failure for the same activity and round, a new repair reference present in observed snapshot evidence, and no prior retry claim. The failed attempt's round is authoritative; caller-chosen new rounds do not reset the breaker. Concurrent retry claims serialize and only the first can be admitted.
- **F3 — monotonic snapshots:** snapshots must retain the full mission activity inventory, cannot move attempts/status backward, and cannot mutate or reopen `passed`, `waived`, or `not_applicable` work.
- **F4 — trusted writes:** `continuity.recorded` requires the canonical mission document (including via CLI `--mission-file`) and validates the snapshot schema, mission digest, activity inventory, dependency ordering, blocker propagation, failed-record linkage, and observed evidence before writing. The same checks run before claims consume persisted state.
- **F5 — journal recovery:** an incomplete final JSONL record is copied byte-for-byte to `events.jsonl.corrupt-<sha256>` before the journal is atomically repaired. Valid prior records remain in order. Claims stay blocked until a complete validated snapshot references every quarantine file for every affected mission. If the damaged bytes do not identify a mission, recovery remains globally blocked for manual review. Corruption in an earlier record fails closed.
- **Validator counterproofs:** new behavioral cases exercise all four findings from the independent mutation probe: mission digest mismatch; terminal state without observed evidence; activity advanced before dependencies; active/passed descendant of a local blocker. These assertions directly require each guard's error.
- **F6 wording:** `validate_execution_for_mission` checks checkpoint reference linkage and SHA-256 text shape only. It does not compare that digest with a checkpoint chain. A cryptographic chain check must use the checkpoint-chain verifier; this validator does not claim to perform it.
- **F7 (deferred EC5/EC6):** claims have no expiry/release lifecycle, and `running`/`uncertain` work has no operational recovery owner transfer. The native Traycer lifecycle remains untested here.
- **F8 (residual local limitation):** failure fingerprints with none of the stable fields (`category`, `phase`, `environment`, `symptom`) still collide on the empty-field digest. Generic non-continuity idempotency keys still return the first event without comparing payloads.
- **F9 (residual local limitation):** the `required` flags on criteria and activities remain informational; optional activities are still treated like required activities in readiness and completion.

These residual limitations are documented and were not expanded into this F1–F5 correction scope.

## Rework Circuit Breaker follow-up (2026-12-01)

The follow-up against `f434f6b` addressed two local transition defects without changing the EC1–EC4 architecture:

- Claim replay now checks the current ownership observation, latest validated snapshot, blockers/suspension, activity status, attempt and dependency eligibility. The idempotency key identifies an existing claim; it does not preserve authority after the activity completes or current conditions stop execution. A still-running activity can resume only through its matching claim and only while it remains eligible.
- If `continuity.recorded` was appended but recovery acknowledgement was interrupted, exact replay re-runs the validated, per-mission acknowledgement under the existing journal lock. Recovery markers remain until every listed mission is reconciled; replay for one mission cannot clear another mission's unresolved recovery state.
- The requested counterproof set covers replay after completion, global block/suspension, ownership change, legitimate replay without duplicate append, append-before-ack interruption, recovery with the same idempotency key, partial multi-mission reconciliation, and inconclusive evidence preserving the blocker and quarantined bytes. Focused retry/F1–F2, rollback, journal recovery and four validator-guard counterproofs also passed.
- Two isolated mutation probes disabled the new current-state replay guards and same-key recovery acknowledgement; their corresponding counterproofs failed as intended. Mutants ran only in temporary copies.
- Evidence records marked `observed` are validated as snapshot references and required for terminal/retry states, but the EC-01 path does not dereference artifacts, authenticate their producer, or establish their substantive truth. Quarantined journal bytes are separately preserved and SHA-256 checked against their filenames. `validate_execution_for_mission` checks checkpoint reference linkage and digest shape, not checkpoint-chain integrity.
- F1/F2 remain enforced: retry claims are exclusive and bound to the recorded failure round; retries require a documented failure and a new observed repair reference. Optional activity flags remain informational and optional activities are treated as required for eligibility/completion (F9). Claims still have no expiry/release/operational ownership-transfer lifecycle (F7, EC5/EC6). These limits were not broadened in this follow-up.

Validation on the follow-up worktree: full suite 375 passed, 0 failed, 0 skipped; `py_compile` passed; smoke 7/7 passed; `git diff --check` passed. No deployment or operational integration was exercised.

## Validation at original checkpoint `df6b4a0`

The initial EC-01 implementation reported the following before the independent review corrections:

- `python3 -m unittest discover -s tests -p 'test_*.py' -q`: 361 passed, 0 failed, 0 skipped.
- `python3 -m py_compile *.py intel/*.py`: passed.
- `python3 jarvis.py smoke`: passed all 7 smoke steps.
- `git diff --check`: passed.

Fresh provider aggregate at closeout: Codex ambient 4% short-window / 66% weekly, reset times reported by Traycer; initial sample was 0% / 65%. This account-level delta is not attributable solely to the task. Incremental paid cost: R$ 0. Runtime duration and individually attributable usage: unavailable. Human interventions: none after the original authorization. Disk at closeout: 13 GiB free; no cleanup performed.

## Correction validation

On the corrected worktree, before the F1–F5 commit:

- `python3 -m unittest discover -s tests -p 'test_*.py' -q`: 368 passed, 0 failed, 0 skipped.
- `python3 -m py_compile *.py intel/*.py tests/*.py`: passed.
- `python3 jarvis.py smoke`: 7/7 steps passed.
- Continuity snapshot schema JSON parse and `git diff --check`: passed.
- Mutation probes removed each of the four `validate_execution_for_mission` guards in isolated temporary copies; all four corresponding counterproof assertions failed as intended. No mutant touched this worktree.
- The full suite includes the retry, rollback, evidence, recovery, and validator counterproofs plus resilience regressions.

Fresh Codex ambient telemetry before closeout: 6% short-window / 67% weekly. Disk: 14 GiB free (93% occupied); no cleanup performed. Account-wide usage cannot be attributed solely to this task; paid cost remains R$ 0.
