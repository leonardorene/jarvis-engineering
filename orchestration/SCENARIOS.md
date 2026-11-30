# Controlled native drills — prepared, not run

Use a new, disposable Traycer Task bound only to a synthetic repository or temporary checkout. Choose a time with no Sinali work depending on the same provider quota. Do not use operational Jarvis hooks, shared skills, Sinali worktrees or real vault data. The coordinator uses a fixed `jarvis-engineering` commit and records the contract version in each artifact. The operator supplies explicit agent permissions according to the current Traycer guide and task authorization. Keep the old worktree and evidence until the drill is reviewed.

## Contract consumption by a Traycer coordinator

1. Read `orchestration/contracts/*.json` and this README from the pinned repository commit. Check `contract_version` and the task's canonical source reference before dispatch.
2. Use native `agent selection-guide`, model/profile list, and `agent profile-rate-limits` for a fresh quota observation. If quota is unavailable or only cached, write `unknown`/`defer`; do not select that candidate. Validate the route record locally with `validate.py route`.
3. Write a compact execution record pointing to task artifacts, test output and the worktree HEAD. Validate it locally. Use native roles for ownership, verifying no overlapping claims; roles alone are not locks.
4. Delegate through native `agent create` or `agent send --expect-reply`. Provide the pinned contract paths and artifact references, not full transcripts. Record the response ID. Receive a reply through the native reply thread or `agent inbox`; validate the returned execution record and the transition with `validate.py handoff` (with `--mission` for completion) before resuming coordination.
5. If a provider fails, use the fallback contract and native stop, role release/claim, fork/configure or a new native agent as appropriate. Never add a separate dispatcher, listener or LLM gateway. A validator failure leaves the task blocked and preserves all artifacts.

## Return-to-coordinator drill

Given a synthetic one-file change with a test and a coordinator awaiting a native reply thread, create one developer agent in the disposable Task. The developer sends a compact result using the response ID. Without a new human prompt, the coordinator must receive the reply, validate evidence and move `implementing → reviewing` or `validating` using the pinned contract. Capture the response ID, inbox delivery observation, both record hashes, worktree HEAD and validator output. If the coordinator does not resume without a prompt, record **FAIL** for automatic return even if `agent inbox` can recover the message. Status: run twice on 2026-11-29 (`evidence/return-drill-2026-11-29/`): automatic return PASS in both; task FAIL in run 1, PASS in run 2.

## Fallback drill

Given a synthetic task whose first executor has produced a checkpoint, simulate provider unavailability without exhausting or changing a real account. Record observed status and quota as `unknown`/`defer` where appropriate. Stop or verify the old turn inactive, relinquish its exact role claim, verify absence, then select an available second model from Traycer's current catalog and quota view. Claim the new role and verify it, preserve all prior artifact and evidence references, and transfer the compact handoff. The second executor resumes from the checkpoint and runs the synthetic test. Capture old status, role release, new claim, both agent IDs, response IDs, record hashes, test output and `validate.py handoff --transfer` result (and `--mission` for completion). A missing status, release, new claim, artifact or quota observation leaves the transfer **BLOCKED**. Stop after three attempts. No real session has passed this drill. Steps: `RUNBOOK-TRANSFER.md`.

## Acceptance record

Record each drill as PASS, FAIL, BLOCKED or NOT RUN with Traycer version, provider/model/reasoning, disposable Task ID, repository commit, timestamps, exact commands, observed result, expected result and retained artifact references. Do not convert CLI help, fixture tests or an owner report into a live PASS. Do not run these drills while the active Sinali execution could be affected.
