# Release readiness: revision-bound evidence

`proactive.release_readiness(analysis, required, ci, evidence, revision, snapshot, required_checks)` reports `ready: true` only when every piece of release evidence is bound to **one immutable target revision** and to **the exact snapshot the analysis consumed**. Missing, malformed, divergent or legacy input fails closed with a reason. It never raises. The CLI prints `ready: false` and exits 1 when the analysis itself is unusable.

## Provenance chain
Invariants, negative tests and their status are in [PROVENANCE-MATRIX.md](PROVENANCE-MATRIX.md).

```
gh pr list --json …,mergeCommit   (adapters.PR_FIELDS)
  -> contracts.normalize_pr        merge_commit = mergeCommit.oid (lowercased; None when absent)
  -> jarvis_intel.py snapshot --prs REPO=FILE --repositories REPOS.json
  -> jarvis_intel.py analyze       analysis.snapshot_digest = contracts.snapshot_digest(snapshot)
  -> proactive.py --snapshot SNAPSHOT.json …   recomputes the digest and requires equality
  -> git -C repositories[repo].path cat-file -t (exact type commit) / merge-base --is-ancestor   (read-only)
```
`snapshot_digest` is `sha256:` over canonical JSON (sorted keys, no whitespace, UTF-8, no NaN). Formatting and key order do not change it. Any change to the content does, including `acquired_at`. Two different snapshots with the same `acquired_at`, or with none, are therefore told apart. An analysis without a digest (produced before this change) must be re-run.

## Inputs and their source of truth

| Input | Source | Trusted for |
| --- | --- | --- |
| `revision` | operator | the release candidate: a full lowercase commit id (40-hex SHA-1 or 64-hex SHA-256). Branches, tags, short or uppercase SHAs are rejected. |
| `analysis` | `jarvis_intel.py analyze` (v0.5) | closed status; **canonical gates**; `snapshot_digest` |
| `snapshot` | `jarvis_intel.py snapshot` (digest must match the analysis) | **completion** (`state_type == 'completed'`; `canceled` is rejected), **merge** (a linked PR with `state == 'merged'` and a full-SHA `merge_commit`), repository paths (`--repositories`) |
| local git | read-only queries in `repositories[pr.repo].path` | the target revision exists, and every merged PR's `merge_commit` is an ancestor of it (or equal to it) |
| `evidence` | caller | per-issue gate results `{gate: {"status": "pass", "revision": <target>}}` and an optional `profile` (added to the canonical set) |
| `links` | operator (`--links`), reviewed with the release; **not authenticated** | the implementation link: `[{"issue", "repo", "number"}]`, exhaustive for the required issues, exact keys, no extras or duplicates |
| `required_checks` | operator, from a trusted inventory (branch protection / workflow definition) | the CI checks that must pass |
| `ci` | caller (CI export) | runs `{"name", "status", "at", "sha"}` |

Caller booleans such as `completed: true` or `merged: true` are not evidence. They are ignored.

## Rules
- **Canonical gates:** the union of:
  - the assessment's `gates`, `profile_gates` and `spec_required_gates`, plus the gates of every profile in `risk.profiles`;
  - the mission's `quality_gates.gates` and `spec_required_gates`, plus the gates of every profile in `quality_gates.profiles`;
  - the gates of the declared `profile`.

  The assessment is also **recomputed from the digest-verified snapshot** (`pipeline.assess_all`). Its gates are always required, and an analysis or mission whose gate set differs from the recomputed one is rejected. An edited analysis therefore cannot drop a gate.

  Each gate must be `pass` at the target revision. A gate that passed on another revision, a bare `"pass"` string (legacy) or a missing gate blocks. An issue without an assessment blocks, and so does an unknown canonical or declared profile.
- **Shape:** the presented snapshot must be in canonical normalized form (see the shape rules in PROVENANCE-MATRIX.md). Otherwise nothing is read from it.
- **Uniqueness:** the presented snapshot must hold one record per issue id (case-insensitive) and one per `(repo, number)` pull request. A duplicate blocks before any completion or merge decision, even when the digest matches, because a last-record-wins lookup could pick the favourable record.
- **Completion and merge:** the issue blocks when any of these holds:
  - the snapshot digest differs, or the issue is not `completed`;
  - the release link map (`--links`) has no entry for the issue, or a mapped `(repo, number)` is not a merged PR in the snapshot. PR free text (title, branch, body, `issue_refs`) is never evidence;
  - the target or a merge commit is not a complete object id for the repository's object format (40 hex in sha1, 64 in sha256; it must resolve literally to itself), or
  - the target or a merge commit is not exactly a `commit` object (an annotated tag, tree or blob is rejected);
  - a merged PR has no full-SHA `merge_commit` or no repository path;
  - the target revision is absent from the repository;
  - the merge commit is not contained in the target.
- **CI timestamps:** `at` is parsed into UTC. Accepted forms are ISO-8601 **with** an offset (`Z` or `±hh:mm`) or a number. A number is legacy and is read as UTC epoch seconds, on the same axis as strings. Naive local times, unparseable strings, booleans, NaN, infinities and out-of-range values (overflow) are rejected. Order is chronological, never lexicographic. Two runs of one check on the target at the same instant with different verdicts are ambiguous and block.
- **CI checks:** `required_checks` must be an explicit, non-empty list. For each required check, the latest run on the target SHA must pass. Runs on other SHAs never count. A non-required check whose latest run on the target failed also blocks. `regressions` skips malformed runs instead of crashing.

## Remaining trust gaps (fail closed, not inferred)
- The snapshot and the CI export are still files supplied by the operator. The digest proves that the analysis and the snapshot belong together, not that GitHub or Linear produced them. That would need signed provenance, which no contract defines yet.
- Gate results are caller-supplied, though bound to the revision. Authorized attestation is not implemented, and no external authority is assumed.
- The required-check inventory has no contract file yet. It is passed per run with `--required-check`.

## CLI
```
jarvis_intel.py snapshot --linear L.json --prs o/r=PRS.json --repositories REPOS.json > SNAP.json
jarvis_intel.py analyze SNAP.json > A.json
proactive.py A.json --snapshot SNAP.json --ci CI.json --evidence EV.json \
  --release-required SNL-1 --required-check unit --required-check lint --links LINKS.json --revision <full sha>
```
