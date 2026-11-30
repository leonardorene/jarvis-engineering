# Jarvis v1.0 final release candidate

State: **release candidate approved by the owner on 2026-11-30 at `3303534`, with the documented limitations; v1.0 functional scope frozen**. No remote merge, publication, operational installation or global activation has happened. Incremental cost: **R$ 0**. Provider reserve: **20% minimum**. Validation uses sanitized fixtures and disposable local targets; no Sinali work was performed.

## Acceptance matrix

| Criterion | Evidence required | Result |
| --- | --- | --- |
| Worktree and Traycer project discovery works across provider bootstraps | Git common-dir source checkout tests on ordinary and Git worktree paths; Codex, Claude, Copilot and Traycer bootstrap inputs; current integration worktree resolves to Jarvis Orchestrator | PASS, local |
| Mission quality gates are preserved | Complete execution satisfies the union of profile, mission and spec gates; missing extra gate and downgraded handoff both block; completion requires canonical mission | PASS, local |
| Recovery restores verified checkpoint bytes | Tamper detected; anchored content restored; escape capture and predictable temporary-link overwrite rejected | PASS, local |
| Installed payload matches its source | Source, staging and post-copy source digests agree; source mutation rejects install; nested manifest is verified | PASS, local |
| Current distributable fixtures contain no private provider or backlog metadata | Fixture references are synthetic; scan found no account usage, reset timing, real backlog ID or private aggregate in current Markdown/JSON | PASS in current tree; Git history caveat below |
| Scheduled continuation is reusable without a daemon | One-shot launchd procedure documents a single trigger, atomic fired marker, observation and teardown; no `KeepAlive` | Documented; prior one-shot delivery was observed |
| Independent review is complete | RC hardening: six material issues fixed, focused rereview passed. Release-evidence gate: six Codex review rounds, final PASS. Route gate: pre-edit review (8 findings), final review conditional PASS (P2 fixed in `bde4ffe`), claim-identity fix targeted review PASS | PASS; history caveat below |
| Release evidence is bound to one immutable revision | `release_readiness` requires a full lowercase commit id (SHA-1 or SHA-256 length per repository format), CI and gates bound to it, the analysis `snapshot_digest`, merged PRs whose `merge_commit` is an ancestor of the target, and an explicit issue → PR map; `PROVENANCE-MATRIX.md` 79 invariants | PASS, local and CI; map semantics are operator authority (L10) |
| Route admission is mission-bound | `ROUTE-ADMISSION.md` matrix, 47 rows: binding, closed context schema, capabilities, exact authorized scopes, conservative scope/worktree overlap, any overlapping claim blocks regardless of declared agent, fresh telemetry, 20% reserve, lowest sufficient tier | PASS, local and CI |
| Consolidated suites and documentation are current | 346 orchestration, 36 Memory Core, 7 installer tests; `check_contract`; `e2e.py`; CLI smoke 7/7; `git diff --check` | PASS, local; CI Offline checks green on `3303534` (push 46404767426, pull_request 46404775407, first attempt) |
| Publication, isolated installation, gradual activation and rollback are prepared | Human-gated sequence below; no command is executed here | Prepared |
| Sinali pilot proposal is ready without execution | Proposed scope and boundaries below; no issue, branch, agent or source change created | Prepared |

## Release and installation plan (proposal)

1. Done: the owner reviewed this matrix and approved the RC at `3303534`. Merge order: see *Consolidation order*.
2. After explicit approval, merge only through the repository's existing PR/CI path. Require all checks on the final candidate revision and record the merged SHA before tagging. A public package must be a reviewed clean `git archive` source snapshot because earlier Git history contains operational metadata; scan the exact archive before publishing.
3. Install to an explicit, isolated user target. The exact commands are under *Canary install, verification and rollback*. Do not change provider hooks or global defaults at this stage.
4. Gradual activation requires a separate owner decision: first one disposable workspace and one authorized operator, then a small allowlist of non-production tasks, and only later any wider scope. Keep the 20% reserve and require fresh availability/quota observations for routing.
5. Rollback uses the install target's previous version and verified manifest (see the canary section). Verify the restored version and smoke before resuming work. If integrity verification fails, stop and preserve both versions for investigation.
6. Publication, global activation and production/Sinali use each require separate explicit approval. This document does not grant any of them.

## Consolidation order (no duplicate commits)

Every open PR head is an ancestor of the PR #7 head. That covers #2 (v0.3), #3 (v0.4), #4 (v0.5), #5 (v0.6–v1.0 offline) and #6 (memory-core lock diagnosis), and `main` too. Verified with `git merge-base --is-ancestor <head> origin/codex/jarvis-integration-candidate` for each. PR #1 is already merged.

1. Before merging, re-check that each head is still an ancestor of the PR #7 head (command above) and that CI is green on the final PR #7 head.
2. Retarget PR #7 from `codex/jarvis-v0.4-resilience` to `main`, then merge it with a **merge commit**. `main` is an ancestor of the head, so a fast-forward is also valid. **Do not squash or rebase**: either rewrites the commits that #2–#6 already contain (the five stacked merges included) and duplicates them.
3. GitHub marks #2 and #6 (base `main`) as merged once their heads are in `main`. Close #3, #4 and #5 (stacked bases) with a comment pointing at the PR #7 merge commit, without merging them separately.
4. Record the merged SHA, then tag `v1.0.0` on that SHA. The tag is a publication step and needs its own approval.

## Canary install, verification and rollback

Platform payload (`orchestration/`, versioned by `jarvis.py`). Run from the reviewed source tree, with an isolated target that no hook or global default points to:

```sh
T="$HOME/.jarvis-platform/canary-v1.0"            # isolated; never the operational home
python3 orchestration/jarvis.py install "$T" v1.0.0 # stages, compares source/staged digests, writes MANIFEST.json, sets current
python3 orchestration/jarvis.py verify "$T"         # expect {"ok": true, "version": "v1.0.0"}
python3 "$T/versions/v1.0.0/jarvis.py" smoke        # installed copy; expect every step ok
python3 "$T/versions/v1.0.0/e2e.py"                 # installed copy; expect exit 0
```

To upgrade, run `install "$T" <new-version>`. The old version becomes `previous`.

Rollback:
- `python3 orchestration/jarvis.py rollback "$T"` repoints `current` to `previous` after re-verifying that version's manifest digest. Then run `verify` and the installed-copy smoke again.
- A first install has no `previous`, so `rollback` refuses. To roll back a first canary, remove the isolated target `"$T"`. It holds no operational state.
- If `verify` or the rollback integrity check fails, stop, keep both version directories and investigate.

These commands were checked on 2026-11-30 against a disposable temporary target from `3303534`:
- `install` and `verify` returned ok, and the installed-copy smoke and `e2e.py` passed.
- `rollback` after a first install refused with `no previous version to roll back to`.
- After `install v1.0.1`, `rollback` returned to `v1.0.0` and `verify` was ok.

The hook installer (`installer/install.py`, Memory Core hooks) is separate and is **not** part of the canary. Its `preflight`, `dry-run`, `install`, `verify` and `rollback --backup` commands are in the root README. Run them against a disposable `--home`, never the operational home, until activation is approved.

## Sanitized source package

The public artifact is a `git archive` of the approved commit, never the Git history. It is built and checked locally, then stored privately until publication is approved:

```sh
C=<approved full SHA>; O="$HOME/.jarvis-platform/private/release-v1.0"; mkdir -p "$O"
git archive --format=tar --prefix=jarvis-engineering-v1.0.0/ "$C" > "$O/jarvis-engineering-v1.0.0.tar"
shasum -a 256 "$O/jarvis-engineering-v1.0.0.tar"   # recorded checksum
```

`git archive --format=tar` is deterministic for a given commit (mtime = commit time), so anyone can rebuild the archive and check the checksum. The manifest lists every file with its SHA-256, size and the source commit. Before any publication, run the privacy scan again on the exact archive.

## v1.1 backlog (preserved, not v1.0 scope)

- **Quota control per provider account:** stop thresholds must count coordinator and reviewer turns, with a margin above the 20% reserve. During the route gate the reserve was exceeded by one point; this is recorded as an operational incident.
- **Memory Core CI stability:** `test_concurrent_stop_events_preserve_distinct_entries` is intermittent under lock contention, and reruns pass. Deflake it without weakening it.
- **Engineering efficiency:**
  - agree the counterproof script and the matrix rows before implementing;
  - transfer between providers through checkpoint commits;
  - reuse existing reviewers;
  - cap review rounds (the release gate took six).
- **Route admission:** verifiable agent identity for claims, an optional `max_observation_age`, and independent-reviewer roles enforced at admission.
- **Release evidence:** semantic verification of the operator issue → PR map.
- **Real execution:** a non-synthetic E2E executor, and a supervised Sinali pilot only after approval.

## Sinali pilot proposal (not executed)

Choose one low-risk, read-only engineering task only after the owner selects a current Sinali issue and its canonical specification. The pilot should produce a mission proposal and acceptance matrix from a sanitized read-only snapshot; it must not create or update a Linear issue, start an agent, create a branch/worktree, edit a Sinali repository, or access production. Require explicit workspace authorization, no conflicting ownership claims, a complete scope and acceptance criteria, and the mission's full quality gates. If any source or permission is missing, the proposal must remain blocked. Success means the owner can verify provenance, gates, reserve decision and next action without any external mutation.

This is a proposal only. No Sinali issue was chosen or run as part of v1.0 hardening.

## Known residual limitations

- `jarvis route` is a mission-bound admission gate (see `ROUTE-ADMISSION.md`): it enforces mission binding, capabilities, workspace authorization, scope/worktree ownership, observation freshness and the 20% reserve. Any overlapping claim blocks admission, whatever agent is declared. Limits: the route context is trusted, unauthenticated operator input and admission is not access control; "fresh" means unexpired rather than recent, and the legacy `--complexity`/`--mission <ID>` CLI forms changed behaviour.
- Release-readiness evidence is bound to one immutable revision and snapshot digest, but the issue → PR map is operator authority. Consistency with PR, merge and SHA is checked; semantic correctness is not (`PROVENANCE-MATRIX.md` L10).
- `jarvis.py rollback` needs a `previous` version. A first install is rolled back by removing its isolated target.
- Live Linear/GitHub acquisition and real-project user journeys are not validated by this offline candidate.
- The deterministic E2E executor is a stand-in. It validates contracts and local state transitions, not provider execution or production behavior.
- The earlier cross-provider drills used disposable synthetic work. They do not establish Sinali acceptance or `LIVE_REAL` behavior.
- The scheduled continuation procedure documents the host mechanism. It does not install or keep a daemon running.
- Checkpoint files embed bounded source bytes and therefore require private storage; the CLI prints only the sequence and digest. Recovery of multiple files is checked before writing, but the final replacements are not one atomic filesystem transaction.
- Earlier Git commits contain the historical provider fixture and operational notes. Any public source release must use a reviewed, clean source snapshot; publishing the Git history requires a separate privacy decision and migration plan.

## Validation boundary

Local suites and CI ran on `3303534` on 2026-11-30. All Offline checks were green on the first attempt. One earlier head, `918dbb6`, needed a single rerun of the known intermittent Memory Core test. This evidence does not establish a deployed release, an operational installation, provider execution or Sinali acceptance. The current-tree privacy scan found no account usage, reset timing or real-backlog identifiers. Earlier Git history remains outside that claim. PR #7 remains draft. The RC is approved; merge, tag, publication and activation still need separate approval.
