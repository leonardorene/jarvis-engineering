# Jarvis v1.0 final release candidate

State: **release candidate under review; no remote merge, publication, operational installation or global activation**. Incremental cost: **R$ 0**. Provider reserve: **20% minimum**. Validation uses sanitized fixtures and disposable local targets; no Sinali work was performed.

## Acceptance matrix

| Criterion | Evidence required | Result |
| --- | --- | --- |
| Worktree and Traycer project discovery works across provider bootstraps | Git common-dir source checkout tests on ordinary and Git worktree paths; Codex, Claude, Copilot and Traycer bootstrap inputs; current integration worktree resolves to Jarvis Orchestrator | PASS, local |
| Mission quality gates are preserved | Complete execution satisfies the union of profile, mission and spec gates; missing extra gate and downgraded handoff both block; completion requires canonical mission | PASS, local |
| Recovery restores verified checkpoint bytes | Tamper detected; anchored content restored; escape capture and predictable temporary-link overwrite rejected | PASS, local |
| Installed payload matches its source | Source, staging and post-copy source digests agree; source mutation rejects install; nested manifest is verified | PASS, local |
| Current distributable fixtures contain no private provider or backlog metadata | Fixture references are synthetic; scan found no account usage, reset timing, real backlog ID or private aggregate in current Markdown/JSON | PASS in current tree; Git history caveat below |
| Scheduled continuation is reusable without a daemon | One-shot launchd procedure documents a single trigger, atomic fired marker, observation and teardown; no `KeepAlive` | Documented; prior one-shot delivery was observed |
| Independent review is complete | Separate reviewer found six material issues; focused rereview passed code corrections; current-tree privacy scan resolved its stale line reference | PASS for current diff; history caveat below |
| Consolidated suites and documentation are current | 202 orchestration, 36 Memory Core, 7 installer tests; `check_contract` and CLI smoke 7/7; `git diff --check` | PASS, local; 0 reported failures/skips |
| Publication, isolated installation, gradual activation and rollback are prepared | Human-gated sequence below; no command is executed here | Prepared |
| Sinali pilot proposal is ready without execution | Proposed scope and boundaries below; no issue, branch, agent or source change created | Prepared |

## Release and installation plan (proposal)

1. Human reviews this matrix, residual limitations, independent review and CI for PR #7. Resolve the PR stack/base ordering before any merge so integrated commits are not applied twice.
2. After explicit approval, merge only through the repository's existing PR/CI path. Require all checks on the final candidate revision and record the merged SHA before tagging. A public package must be a reviewed clean `git archive` source snapshot because earlier Git history contains operational metadata; scan the exact archive before publishing.
3. Install to an explicit, isolated user target such as `~/.jarvis-platform/canary-v1.0/` using `jarvis install <target> <version>`. Verify the manifest and run the installed-payload smoke there. Do not change provider hooks or global defaults at this stage.
4. Gradual activation requires a separate owner decision: first one disposable workspace and one authorized operator, then a small allowlist of non-production tasks, and only later any wider scope. Keep the 20% reserve and require fresh availability/quota observations for routing.
5. Rollback uses the install target's previous version and verified manifest. Verify the restored version and smoke before resuming work. If integrity verification fails, stop and preserve both versions for investigation.
6. Publication, global activation and production/Sinali use each require separate explicit approval. This document does not grant any of them.

## Sinali pilot proposal (not executed)

Choose one low-risk, read-only engineering task only after the owner selects a current Sinali issue and its canonical specification. The pilot should produce a mission proposal and acceptance matrix from a sanitized read-only snapshot; it must not create or update a Linear issue, start an agent, create a branch/worktree, edit a Sinali repository, or access production. Require explicit workspace authorization, no conflicting ownership claims, a complete scope and acceptance criteria, and the mission's full quality gates. If any source or permission is missing, the proposal must remain blocked. Success means the owner can verify provenance, gates, reserve decision and next action without any external mutation.

This is a proposal only. No Sinali issue was chosen or run as part of v1.0 hardening.

## Known residual limitations

- `jarvis route` is a mission-bound admission gate (see `ROUTE-ADMISSION.md`): it enforces mission binding, capabilities, workspace authorization, scope/worktree ownership, observation freshness and the 20% reserve. Any overlapping claim blocks admission, whatever agent is declared. Limits: the route context is trusted, unauthenticated operator input and admission is not access control; "fresh" means unexpired rather than recent, and the legacy `--complexity`/`--mission <ID>` CLI forms changed behaviour.
- Release-readiness evidence is caller-supplied and not yet bound to one immutable target revision.
- Live Linear/GitHub acquisition and real-project user journeys are not validated by this offline candidate.
- The deterministic E2E executor is a stand-in. It validates contracts and local state transitions, not provider execution or production behavior.
- The earlier cross-provider drills used disposable synthetic work. They do not establish Sinali acceptance or `LIVE_REAL` behavior.
- The scheduled continuation procedure documents the host mechanism. It does not install or keep a daemon running.
- Checkpoint files embed bounded source bytes and therefore require private storage; the CLI prints only the sequence and digest. Recovery of multiple files is checked before writing, but the final replacements are not one atomic filesystem transaction.
- Earlier Git commits contain the historical provider fixture and operational notes. Any public source release must use a reviewed, clean source snapshot; publishing the Git history requires a separate privacy decision and migration plan.

## Validation boundary

Local suites ran on this final hardening diff atop `4afa9a9` on 2026-11-30. They do not establish CI, a deployed release, an operational installation, provider execution or Sinali acceptance. The independent reviewer confirmed the code corrections in a focused pass. The privacy concern about the current tree was checked again: the cited line now contains no reset time, and the current Markdown/JSON scan has no matching account usage or real-backlog identifiers. Earlier Git history remains outside that claim. PR #7 remains draft for human approval.
