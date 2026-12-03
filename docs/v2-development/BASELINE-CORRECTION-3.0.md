# Baseline correction — Jarvis 3.0 RC2

## Status

This branch is **superseded, reference only, DO NOT MERGE**. No release, native dispatch, change to main, or installation is authorized by this document.

Reported canonical local baseline: Jarvis 3.0 RC2 CP016, commit `088cb06`, branch `jarvis/3.0-rc2`. Personal mode homologated on Mac; consultative/manual use GO; supervised/autonomous operation NO-GO. Reported inventory: 30 specs and 47 traced learnings. The 27 SPT-81 lessons are a subset, not the whole inventory and not proof of implementation.

Reported subsequent development candidate: CP017 preview `1247c6c`, with relevance of learnings, requirement/oracle extraction, context and telemetry changes; 33/33 focused tests reported, full regression pending. Do not treat preview as homologated or reset it. On 2026-12-03 the connected GitHub repository could not resolve the 3.0 branch or either short SHA (422); no local checkout was available in the session. These are historical reported identifiers, not remotely verified Git objects.

## Safe continuation on the real checkout

Read-only discovery first:
```sh
git worktree list --porcelain
git branch -avv
git status --short
git show --no-patch --format=fuller 088cb06
git show --no-patch --format=fuller 1247c6c
git merge-base --is-ancestor 088cb06 1247c6c
```
Run on the correct local repository. Inspect any newer heads, commits and evidence, CP016 release manifest, CP017 preview, existing 30 specs and 47 learning entries. Do not reset, overwrite, cherry-pick, merge, push, activate agents or modify operational Sinali on the basis of these commands. Select the actual latest verified development head, preserving the CP016 release baseline and CP017 work; choose the next checkpoint only after inspecting current history.

## Delta audit and development order

| Area | Existing/reported behavior to verify | Required incremental acceptance |
|---|---|---|
| CP017 learning relevance | Requirement/oracle extraction and telemetry improvements, focused tests reported | Run full regression; preserve every previous invariant; verify relevance and oracle provenance |
| Root/subagent fallback | role_router, resilience, grants, checkpoints; budget_exhausted suspends; rate_limit reportedly not first-class | Distinguish provider quota/rate limit, mission budget, security, ambiguous effects and transient failure. Route only eligible approved replacements, with durable independent authority and no self-replacement. |
| Root failover | No automated recovery-to-routing-to-dispatch chain demonstrated | Independent supervisor; revoke/fence old root even if no alternate; monotonic epochs; revalidate grants and reconcile children; durable safe suspension and replay |
| Budget and accounting | Separate native 5h/weekly windows; shared account deltas cannot be attributed automatically | Reserve before launch (including root, reviewer, and closeout); account/model binding, capacity and authorization checks; settle without resetting caps; no extra spend |
| Quality and rework | SPT-81 four generations; reported learning inventory | Acceptance criteria mapped to independent oracles, counterexamples and evidence; targeted review and causal retry; never close a learning merely because recorded |
| Environment/resources | SPT-91 Chromium isolation failures; constrained Mac resources | Capability preflight, causal evidence, disk/RAM/process ownership, no security bypass, no blind retry |
| Runtime evidence | CP016 file integrity not equivalent to operational effectiveness | Native test of forced root loss, no eligible replacement, late old-root result, uncertain child effect, restart/replay, no duplicate dispatch or side effect; independently verified logs |

## Reference candidate review

The 2.x reference commits f993e76, ee429ec and 19bd794 are not transplantable without examining 3.0 contracts. The historical candidate has specific limitations: root rotation was synthetic only, no durable revocation on no-candidate failure, no actual reservation/settlement of root dispatch, no native authentication or fencing, no CI result retrieved. Reuse invariants and test cases rather than code wholesale. In particular, prove candidate account/model and role separation, fence old authority on every effect path, preserve mission budget and immutable authorization, record real reservation before dispatch and fail closed on missing observations. Copilot and Antigravity must not be admitted on unverified quota units or assumptions of provider equivalence.

## Release policy

Separate offline regression, supervised native E2E and autonomous E2E results. No claim of test pass without execution receipts. Do not advance the release baseline or authorize native provider dispatch solely because a synthetic test passed. No changes to main or production. Preserve all original evidence and explicitly record unverified or unavailable facts.

## Current blocker

Obtain access to the correct local 3.0 worktree or publish the correct development ref to the private repository through the owner's established workflow. The old branch must remain historical; implementing against a guessed baseline would repeat the original error.
