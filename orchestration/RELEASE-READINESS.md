# Release readiness: revision-bound evidence

`proactive.release_readiness(analysis, required, ci, evidence, revision, snapshot, required_checks)` reports `ready: true` only when every piece of release evidence is bound to **one immutable target revision**. Missing, malformed, divergent or legacy input fails closed with a reason. It never raises. The CLI prints `ready: false` and exits 1 when the analysis itself is unusable.

## Inputs and their source of truth

| Input | Source | Trusted for |
| --- | --- | --- |
| `revision` | operator | the release candidate: a full lowercase commit id (40-hex SHA-1 or 64-hex SHA-256). Branches, tags, short or uppercase SHAs are rejected. |
| `analysis` | `jarvis_intel.py analyze` (v0.5) | closed status; **canonical gates** (`assessments[issue]`: risk-profile gates, spec-required gates, `gate:` labels, plus `missions[issue].mission.quality_gates.gates` when present) |
| `snapshot` | normalized v0.5 snapshot (`intel.contracts.build_snapshot`) that the analysis was built from; `acquired_at` must match | **completion** (`issues[].state_type == 'completed'`; `canceled` is rejected), **merge** (a linked PR with `state == 'merged'` and a full-SHA `merge_commit`), and the local repository path (`repositories[pr.repo].path`) |
| local git | `git cat-file -e` / `git merge-base --is-ancestor`, read-only, in that path | the target revision exists, and every merged PR's `merge_commit` is contained in it |
| `evidence` | caller | per-issue gate results `{gate: {"status": "pass", "revision": <target>}}` and an optional `profile` (effective quality profile, added to the canonical set) |
| `required_checks` | operator, from a trusted inventory (branch protection / workflow definition) | the CI checks that must pass |
| `ci` | caller (CI export) | runs `{"name", "status", "at", "sha"}` |

Caller booleans such as `completed: true` or `merged: true` are no longer evidence. They are ignored.

## Rules
- **Gates:** the required set is the union of the v0.5 assessment gates, the mission gates and the declared profile's gates (`contracts/quality-policy.json`). Each gate must be `pass` at the target revision. A gate that passed on another revision, a bare `"pass"` string (legacy), or a missing gate blocks. If the issue has no assessment, its gates are unknown and it blocks. An unknown declared profile blocks.
- **Completion and merge:** if the snapshot is missing, does not contain the issue, or the issue is not `completed`, it blocks. It also blocks when there is no merged linked PR, when a merged PR has no full-SHA `merge_commit` or no repository path, when the target revision is absent from the repository, or when the merge commit is not an ancestor of (or equal to) the target.
- **CI:** `required_checks` must be an explicit, non-empty list. For each required check, only runs on the target SHA count, and the latest such run must pass. A later pass on another SHA does not mask a failure on the target, and a re-run on the target supersedes an earlier failure. A non-required check whose latest run on the target failed also blocks. Runs missing `name`, `status` or `at`, a non-list history, or mixed numeric/string timestamps are reported. `regressions` skips such runs instead of crashing.

## Input still needed upstream (fails closed until supplied)
- `intel.contracts.normalize_pr` does not capture the merge commit yet. The `gh pr list --json` adapter must add `mergeCommit.oid` as `merge_commit`. Until it does, every merged PR reports `merge commit not in snapshot as a full SHA`.
- `snapshot.repositories` must name the local checkout path for each PR repository.
- The required-check inventory has no contract file yet. It is passed per run with `--required-check`.
- Gate results are still caller-supplied, but they must be bound to the target revision. Signed or authorized attestation is not implemented. No external authority is assumed.

## CLI
```
proactive.py ANALYSIS --snapshot SNAPSHOT.json --ci CI.json --evidence EVIDENCE.json \
  --release-required SNL-1 --required-check unit --required-check lint --revision <full sha>
```
