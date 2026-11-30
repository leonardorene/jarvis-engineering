# Runbook: ownership transfer and provider fallback (minimal, not live-verified)

Status: the same-provider variant (Copilot to Copilot, simulated reason) passed once on 2026-11-29 (`evidence/ownership-transfer-2026-11-29/`); cross-provider fallback, mid-turn `stop` and orphaned-role recovery are not demonstrated. Use only with explicit owner authorization; never exhaust or alter a real account to test it. Max 3 attempts (`cost-policy.json`); a breach stays blocked for human review.

## Preconditions
- Fresh `route` record for the candidate: `admit` needs usable availability and quota from fresh Traycer observations. Unknown, cached or unsupported quota (for example Copilot `unsupported_provider`) means `defer` unless the owner explicitly authorizes the candidate; record that authorization as evidence.
- Do not fall back onto a provider whose status is `hard_limit` or unavailable.
- Candidate model and reasoning come from `traycer agent list-harness-models <harness>` and the current selection guide, not from this document.

## Steps (coordinator)
1. **Checkpoint**: write an `execution` record (state, worktree path/branch/HEAD, artifacts, evidence, blockers, next step); `validate.py execution`; hash it.
2. **Observe old executor**: `traycer agent list` (activity) and, if needed, `traycer agent transcript`. Save the observation as `status` evidence.
3. **Stop**: `traycer agent stop --id <old>` only if a turn is in progress; list again and confirm idle.
4. **Release role**: `traycer agent role list`, then have the **holder** relinquish its exact claim by message (the coordinator's own `relinquish` is refused for another agent's claim); verify absence in the registry, not from the agent's self-report (one report was stale). Roles are signals, not locks: resolve overlapping claims explicitly. If the holder is unavailable and cannot release its role, no native force-release or orphan recovery exists in CLI 1.5.4, and the transfer is **not validated by the current contract**:
   - do not record `previous_role_released: true`;
   - preserve the checkpoint;
   - marking the claim stale and claiming a differently named role does **not** guarantee exclusive write access (roles are signals, not locks), so the old owner could still write;
   - proceed only with a verifiably isolated successor workspace, otherwise keep the execution blocked;
   - candidate strategy, **not yet demonstrated in this scenario**: a separate Git worktree per owner, with the old owner's worktree left untouched and its output reconciled only after verification. No mechanism was implemented.
5. **Select and create**: new agent with explicit harness/model/reasoning/permission mode and `--cwd <repo path>` (not `folderless`). Verify `dir` in `agent list`.
6. **Claim role** for the new executor; list to verify.
7. **Deliver handoff**: `traycer agent send --expect-reply --to <new>` with the checkpoint path and pinned contract paths, not transcripts. Record the `responseId`.
8. **Record transfer**: `fallback` record (`previous_agent_stopped`, `previous_agent_status_ref`, `previous_role_released`, `previous_release_ref`, `checkpoint_ref`, `handoff_ref`, `new_owner_claim_verified`, `new_claim_ref`, `attempt`). Append the status/release/claim refs to the new `execution` evidence.
9. **Validate**: `validate.py handoff prev.json cur.json --transfer fallback.json --mission canonical-mission.json` when the new record is complete. A missing status, release, claim or artifact reference leaves the transfer **BLOCKED**.
10. **Coordinator change** (not executor): `--coordinator-transfer grant.json` with an observed authorization reference.

## Observed in the same-provider drill
Automatic return, role release by the holder, successor claim, resume without redoing finished work and independent verification all worked. Not proven: byte-identical preservation of partial work (keep a copy or hash of the partial file in the checkpoint), `stop`.

## Preserve
Old worktree, transcript, artifacts and evidence are never deleted. Unobserved metrics stay `null`.

## Acceptance for a future live drill
PASS needs all of: old executor verified inactive, old role absence, new claim verified, new agent resumes from the checkpoint and passes the deterministic test, independent coordinator verification, and `handoff --transfer` exit 0. Anything else is FAIL or BLOCKED. Record with Traycer version, provider/model, timestamps, commands and record hashes.

Helpers (separate branch, offline-validated only): `resilience.py` for checkpoint chains, worktree isolation and recovery decisions; see `V04-V06-INCREMENTS.md`.
