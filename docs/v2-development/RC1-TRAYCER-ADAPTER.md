# RC1 Traycer adapter — capture contract and native acceptance

## Status
Mac operator report at 75202e3: 642/642 tests, isolated install/verify/upgrade/rollback, doctor 17 contracts. No native dispatch. NO-GO remains. The owner deliberately uses a manual Copilot Root; this does not enable automated Copilot dispatch.

## Boundary
traycer_adapter.py and normalize-traycer normalize a versioned interchange envelope, not an asserted Traycer API schema. No live connector or private endpoint guessing. Imported data is operator_observed, auto_enabled=false. A shadow result cannot be used for auto admission. Actual collector and trusted controller attestation remain required. No default accounts, synthetic reset times or fabricated zero-spend evidence.

## Interchange v1
See CAPTURE and MODEL in traycer_adapter.py and test_traycer_adapter.py for exact example shapes. Capture provider/harness, source reference, actual sampled_at and fetch checked_at, account identity evidence and time, auth/availability, explicit five_hour/weekly native percent units, usedPercent/resetsAt, exact model IDs and supported reasoning, separately sourced zero-limit evidence for same account. Model map entry keyed by exact provider/harness/model with reviewed family, tier, capabilities, source and evidence manifest. Unknown models omitted, never inferred from name. Verify map evidence bytes. Account ID is a provider-namespaced stable pseudonym (sha256:...), derived by the future trusted collector from actual stable provider account identity, not display label, path, session, username guess or token. Keep original identity private. A well-formed hash alone is not verification. No usable identity if interface lacks one. Disabled extra usage without actual zero-limit evidence is insufficient.

Expiry is minimum of actual sample/fetch/account/spend + policy age and both resets. No reuse of a cached sample by relabeling fetch time. Units stay native. Copilot unit unverified and excluded. Provider registry has routing disabled even if shape is valid.

CLI: python3 orchestration/jarvis.py normalize-traycer CAPTURE.json MODEL_MAP.json EVIDENCE_ROOT

## Mac acceptance / next work
1. Record Traycer version, supported read-only tool names, documented schemas and sanitized real responses, including exact model IDs, efforts, account identity availability, quota sample time vs fetch time, window labels, resets, unit and zero-spend evidence. Never capture credentials, raw account identifiers or session tokens. If missing, mark unavailable, not guessed. No unsupported endpoints or guard bypass.
2. Version and review exact mapping with capability probes; retain unknown models excluded. Use shadow command only, no live registry writes or promotion. Compare normalized output against real observed source values.
3. Implement a trusted collector with provenance and account binding, not a user-editable JSON elevation path; validate fresh observations under the same admission authority. Keep native dispatch disabled until account/containment/reservation/role/identity and review gates are integrated.
4. Journal hooks: specify current event schemas and paths from installed hooks and native controller; SessionStart/Stop/SessionEnd are observations, never authority to start or finish a claim. Bind verified mission/claim/attempt/round/host/worktree/revision/provider/account to immutable event identity, dedupe, preserve uncertainty, no old-session promotion. Never edit live hooks in this mission. Test disposable fixture replay, truncated writes, duplicate stop/end, stale claim, missing journal, restart and guard failure. Separate implementation after exact hook source inventory.
5. Reviewer policy unchanged: Sonnet medium ordinary, high tier/high reasoning for high risk or complexity, Opus preferred when eligible; independent identity and budget required. No new spend authorization.
6. Benchmark only after actual dispatch and containment acceptance. Run A/B/C matched pilot, preserve failures and unknown telemetry.

Write refusal incident: Root reported novel create/edit operations refused with no effects found; cause unconfirmed, no bypass authorized. Keep existing RC1 and active install intact. CI pending for this checkpoint.
