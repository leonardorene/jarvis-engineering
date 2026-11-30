# Release provenance matrix

The chain below is **one end-to-end contract**: the release is ready only if every link holds, and breaking any single link makes it `ready: false` with a named reason. Rules and inputs: [RELEASE-READINESS.md](RELEASE-READINESS.md).

```
raw tracker export + gh PR export (mergeCommit)       adapters.PR_FIELDS, contracts.normalize_pr
  + operator release link map (issue -> repo#PR)       --links, proactive.release_links (not authenticated)
  -> snapshot (+ --repositories)                      contracts.build_snapshot
  -> analysis / mission (+ snapshot_digest)           pipeline.analyze, pipeline.assess_all
  -> release readiness (revision, CI, gates)          proactive.release_readiness
  -> local git (object exists, merge ancestry)        read-only
```

The tests are in `tests/test_provenance_matrix.py`; each test name starts with its row id. Each row builds the whole chain from the raw fixtures against a temporary git repository (base → feature merged with `--no-ff` → target, plus an unmerged side commit). It then mutates **one** stage. Rows OK1/OK2 prove that the unmutated chain is ready, both in-process and through the three CLIs, so each negative is caused by its own mutation.

Status: **79/79 pass** (2026-11-30, local run; not CI).

## Matrix

| ID | Invariant | Source of truth | Negative test (mutation) | Expected reason | Result |
| --- | --- | --- | --- | --- | --- |
| OK1 | Unmutated chain is ready | all | none | `ready: true` | pass |
| OK2 | CLI chain equals in-process chain; analysis digest equals snapshot digest | `jarvis_intel.py`, `proactive.py` | none | `ready: true` | pass |
| S1 | Analysis is bound to the exact snapshot it consumed | `analysis.snapshot_digest` | edit an issue title after analysis | snapshot digest differs | pass |
| S2 | Substituted snapshot with the same `acquired_at` is rejected | digest | swap PR merge commit after analysis | snapshot digest differs | pass |
| S3 | Re-stamping the snapshot is a content change | digest | change `acquired_at` | snapshot digest differs | pass |
| S4 | Formatting and key order are not content | canonical JSON | re-serialize with indent and unsorted keys | `ready: true` | pass |
| S5 | Analysis without a digest (legacy) is not trusted | digest | drop `snapshot_digest` | re-run analyze | pass |
| S6 | No snapshot, no completion/merge proof | snapshot | snapshot absent | no snapshot | pass |
| S7 | Unserializable snapshot never matches | digest | `NaN` in snapshot | snapshot digest differs | pass |
| A1 | Analysis cannot drop a canonical gate | `assess_all(snapshot)` | remove a label-derived gate from the analysis | assessment differs + gate not passed | pass |
| A2 | Analysis cannot declare an open issue closed | snapshot `state_type` | readiness patched to `closed` | state is not completed | pass |
| A3 | Missing assessment means unknown gates | analysis | delete the assessment | canonical gates unknown | pass |
| A4 | Analysis profile must match the snapshot-derived one | `assess_all` | weaken `risk.profiles` | assessment differs | pass |
| M1 | Spec gates present only in the mission are still required | mission `quality_gates` | inject mission `spec_required_gates: [e2e]` | gate e2e not passed + mission differs | pass |
| M2 | Unknown mission profile blocks | quality policy | mission profile `made_up` | canonical profile unknown | pass |
| M3 | Spec-required gate from the tracker is enforced end to end | issue spec → assessment | SNL-1 (mapped to PR #99) without `e2e`, then with it | gate e2e not passed / ready | pass |
| I1 | Canceled is not completed | snapshot | tracker `statusType: canceled` | issue canceled | pass |
| I2 | Required issue must exist | analysis + snapshot | issue removed from export | unknown issue | pass |
| I3 | Evidence is per issue; another issue's evidence does not count | evidence key | evidence keyed to SNL-13 | gate unit not passed | pass |
| I4 | An empty release is not ready | operator | `required = []` | no required issues | pass |
| P1 | The mapped PR must be merged | snapshot PR `state` | mapped PR `OPEN` | mapped PR o/r#12 is 'open', not merged | pass |
| P2 | The mapped PR must exist in the snapshot by exact (repo, number) | snapshot `pull_requests` | map → `o/r#77`, `O/R#12`, `o/other#12` | mapped PR … not in snapshot | pass |
| P3 | The merge commit must be in the export | `mergeCommit.oid` | field removed | merge commit not in snapshot | pass |
| P4 | Merge commit must be contained in the target | `git merge-base --is-ancestor` | side commit as merge oid | not contained in target | pass |
| P5 | Merge commit must exist in the repository | git | nonexistent oid | ancestry check failed | pass |
| P6 | Merge commit must be a full SHA | regex | 12-char oid | merge commit not in snapshot as full SHA | pass |
| P7 | Repository path is required to verify | `--repositories` | none given | ancestry not verifiable | pass |
| P8 | **Every** mapped PR must be in the target; unmapped PRs are not part of the release | git | merged PR #98 outside target: unmapped → ready; mapped → blocked | PR #98 not contained | pass |
| P9 | A 40-hex merge commit is only an abbreviation in a SHA-256 repository | object format length + literal resolution | `mergeCommit.oid` = first 40 hex of the merge | merge commit … is not a full sha256 object id | pass |
| R1 | Target revision is mandatory | operator | none | not declared | pass |
| R2 | Target must be immutable | regex | `main`, `HEAD`, short, uppercase | not an immutable full SHA | pass |
| R3 | Target must exist in the repository | `git cat-file -e` | unknown SHA (CI/gates moved with it) | target not found | pass |
| R4 | Swapping the target to an unmerged line fails even if CI/gates follow it | git | target = side commit | merge not contained | pass |
| R5 | SHA-256 repository: full 64-hex target and merge are ready (control) | `git rev-parse --show-object-format` | none (`git init --object-format=sha256`) | `ready: true` | pass |
| R6 | A 40-hex target is only an abbreviation in a SHA-256 repository | object format length + literal `rev-parse --verify` | target = first 40 hex of the 64-hex target, CI/gates bound to it | target revision is not a full sha256 object id | pass |
| R7 | Full SHA-1 keeps working; a 64-hex id in a SHA-1 repository is rejected | object format length | SHA-1 repo control, then 64-hex target | not a full sha1 object id | pass |
| C1 | Required checks come from an explicit inventory | operator | inventory absent | not declared | pass |
| C2 | Each required check must have run | CI | `lint` missing | no run on target | pass |
| C3 | Runs on other SHAs never count | CI `sha` | `lint` only on side SHA | no run on target | pass |
| C4 | A later pass on another SHA does not mask a failure on the target | CI | fail on target, pass on side | `ci unit: fail` | pass |
| C5 | Invalid timestamps are rejected | `ci_time` | text, impossible date, bool, None, NaN | timestamp invalid | pass |
| C6 | Naive (offset-less) timestamps are ambiguous | `ci_time` | `2026-11-30T12:01:00` | timestamp invalid or without UTC offset | pass |
| C7 | Order is UTC-chronological, not lexicographic | `ci_time` | `10:00-03:00` (13:00Z) fail vs 12:30Z pass; then a 13:00:01Z pass | `ci unit: fail`, then ready | pass |
| C8 | Same instant, different verdicts is ambiguous | CI | `12:00Z` pass vs `09:00-03:00` fail | conflicting runs | pass |
| C9 | A failing non-required check on the target blocks | CI | `docs` failing | `ci docs (not required): fail` | pass |
| C11 | Out-of-range timestamps are invalid, never raise (API, `regressions`, health report) | `ci_time` | `10**400`, `-10**400`, `inf`, `9999-12-31T23:59:59-23:59`, `0001-01-01T00:00:00+23:59` | timestamp invalid | pass |
| C10 | Absent or malformed CI is reported, not raised | CI | `[]`, dict, `['x']` | no CI / not a list / malformed | pass |
| G1 | Every canonical gate must pass | evidence | no gates | gate unit not passed | pass |
| G2 | Gates are bound to the target | evidence `revision` | gate on side SHA | passed on another revision | pass |
| G3 | Legacy unbound gate is read, never accepted | evidence | `"pass"` string | not bound to a revision | pass |
| G4 | A weaker declared profile cannot drop canonical gates | canonical set | `contract_only` with only `contract` | gate unit not passed | pass |
| G5 | A stronger declared profile adds gates | quality policy | `integration` | gate integration not passed | pass |
| G6 | Unknown declared profile blocks | quality policy | `made_up` | declared profile unknown | pass |
| G7 | Caller booleans are not evidence | snapshot | issue started, PR open, `completed/merged: true`, analysis says closed | not completed + mapped PR not merged | pass |
| U1 | One record per issue id: a duplicate can't let the favourable record win | snapshot `issues` | raw export: SNL-12 canceled **then** completed (digest matches) | duplicate issue id | pass |
| U2 | Same, independent of order | snapshot `issues` | completed then canceled | duplicate issue id | pass |
| U3 | Ids compare case-insensitively | snapshot `issues` | `snl-12` canceled next to `SNL-12` | duplicate issue id | pass |
| U4 | One record per (repo, number) PR | snapshot `pull_requests` | PR #12 merged + PR #12 open | duplicate pull request o/r#12 | pass |
| U5 | A text PR number is not canonical (and would also be a duplicate by text) | snapshot shape + uniqueness | `12` and `"12"` (hand-built snapshot, analysed, digest matches) | number is not a positive integer | pass |
| U6 | Same number in another repo is a different PR (no false positive) | `(repo, number)` | o/r#12 + o/other#12 | no uniqueness reason | pass |
| L1 | A quoted closing line is not evidence | release link map (operator) | body `> Closes SNL-12`, no map | release link map not provided | pass |
| L2 | A fenced closing line is not evidence | map | body with ```` ``` ```` fence around `Closes SNL-12`, no map | map not provided | pass |
| L3 | Follow-up wording is not evidence | map | `Fix SNL-12 in a separate PR`, no map | map not provided | pass |
| L4 | Even a canonical closing line plus title is not evidence | map | `Closes SNL-12` + title `SNL-12 …`, no map | map not provided | pass |
| L5 | The explicit map is the link, whatever the PR text says (positive) | map | body `Does not implement SNL-12` / empty / unrelated, map present | `ready: true` | pass |
| L6 | The map has a canonical shape (one class) | `proactive.release_links` | 11 subcases: not a list, empty, extra `reviewed: true`, missing key, non-object entry, lower-case issue, repo empty/list, number text/bool/0 | `release link …` reason | pass |
| L7 | The map covers every required issue | map | release SNL-12 + SNL-13, map only SNL-12 | SNL-13: no entry in the release link map | pass |
| L8 | The map names no issue outside the release | map | extra entry for SNL-13 | names SNL-13, not a required issue | pass |
| L9 | No duplicate map entries | map | same entry twice | duplicate SNL-12 -> o/r#12 | pass |
| L10 | **LIMIT (documented):** the map is unauthenticated operator authority | map | SNL-12 mapped to merged PR #13 whose merge is in the target | `ready: true` (accepted; only review of the map can refute it) | pass |
| L11 | CLI requires and reads the map | `--links` | with map / without / unreadable | ready / map not provided / links unreadable | pass |
| T1 | The target must be a commit object, not an annotated tag pointing at one | `git cat-file -t` (no dereference) | target = annotated tag OID of the target commit, CI/gates bound to it | target revision is a tag | pass |
| T2 | The merge commit must be a commit object | `git cat-file -t` | `mergeCommit.oid` = annotated tag OID | merge commit … is a tag | pass |
| T3 | The target is never a tree or blob | `git cat-file -t` | target = tree OID | target revision is a tree | pass |
| T4 | SHA-256: an annotated tag target is still rejected | `git cat-file -t` | target = 64-hex tag OID | target revision is a tag | pass |
| F1 | Non-canonical snapshot records never raise and never link (one class) | `proactive.snapshot_shape` | 15 subcases: PR `repo` list/empty, `number` dict/bool/0, `issue_refs` dict, string (`SNL-123`) or lower-case id, non-object PR, PRs as dict, issue id int, `state_type` list, issues as string, repositories list, path list | `snapshot …` shape reason | pass |
| F2 | A canonical snapshot passes the shape check (no false positive) | `snapshot_shape` | none | no reason | pass |
| X1 | Malformed analysis/required/evidence never raise | — | string required, list evidence, `[]` analysis | `ready: false` | pass |
| X2 | CLI reports unreadable inputs without a traceback | CLI | broken analysis / snapshot JSON | exit 1 / `snapshot unreadable` | pass |

## Guard coverage (mutation check)
Each guard below was disabled in a scratch copy and the matrix rerun. Every mutant was caught:

| Disabled guard | Failing rows |
| --- | --- |
| snapshot digest equality | 4 |
| merge ancestry (`--is-ancestor` exit 1) | 3 |
| analysis/snapshot assessment divergence | 2 |
| recomputed canonical gates always required | 1 |
| naive timestamp rejection | 1 |
| same-instant conflict | 1 |
| CI SHA filter | 2 |
| canceled rejection | 1 |
| snapshot uniqueness | 5 (U1–U5; reproduced the reported `ready: true` before the fix) |
| canonical snapshot shape | 16 (F1 subcases, U5; raised or returned `ready: true` before) |
| link map required (default derived instead) | 5 (L1–L4, L11) |
| map exhaustive for required issues | 1 (L7) |
| map has no extra issues | 1 (L8) |
| map entries have exactly issue/repo/number | 1 (L6 `reviewed`) |
| mapped PR must be merged | 2 (P1, G7) |
| exact target object type | 2 (T1, T3) |
| exact merge object type | 1 (T2) |
| overflow-safe timestamps | 4 (C11 subcases raised `OverflowError`) |
| exact object id per repository object format (`_exact_oid`) | 3 (R6, P9, R7; R6/P9 returned `ready: true` on `54401e4`) |

On the pre-fix code (`9d21a01`) rows T1–T3, F1, F2 and C11 fail or raise, so each reproduces its finding. The L rows were redesigned in the link-map pivot: PR free text (`issue_refs`, or the `closes` parser of `d8fba48`, now removed) is never implementation evidence.

## Shape, link and object rules
- **Shape:** the presented snapshot must be in the canonical normalized form. That means `issues` is a list of objects with string ids, and `pull_requests` is a list of objects with a non-empty string `repo`, a positive integer `number`, and `issue_refs` as a list of canonical upper-case issue ids. `repositories` is `{name: {path: str}}`. Otherwise readiness reads nothing from it, so a wrong type can neither raise nor match by substring or dict membership.
- **Implementation link:** the release gate accepts only the operator's **release link map** (`--links`): `[{"issue", "repo", "number"}]`, exactly those keys. It must be exhaustive for the required issues, name no other issue and contain no duplicates. Each entry must match a merged PR in the snapshot by exact `(repo, number)`, whose merge commit is then type- and ancestry-checked. PR free text (title, branch, body, `issue_refs`) is discovery and reconciliation only. The `closes` body parser of `d8fba48` was removed: quotes, code fences and follow-up wording defeated it, and no text rule is a sound proof. The map is **not cryptographically authenticated**. Its trust comes from being reviewed in the change that ships it, and flags such as `reviewed: true` are refused rather than trusted (L6, L10).
- **Full object ids:** the target and every merge commit must be complete ids for the repository's object format (`git rev-parse --show-object-format`: 40 hex for sha1, 64 for sha256), and `git rev-parse --verify <oid>^{object}` must return the input literally. A 40-hex string in a SHA-256 repository is an abbreviation that git would otherwise resolve.
- **Object types:** the target and every merge commit must have exact object type `commit` (`git cat-file -t`, no `^{commit}` dereference). Annotated tags, trees and blobs are rejected.

## Uniqueness rule
Readiness checks uniqueness on the presented snapshot, after the digest matches and before any completion or merge decision. A duplicate issue id or `(repo, number)` makes the snapshot ambiguous. Readiness then reports it and takes no completion, merge or gate decision from that snapshot, so the result is `ready: false`. `build_snapshot`/`analyze` are unchanged, so legacy snapshots are still read. They simply cannot be released while ambiguous.

## Trust boundaries that remain (blocked, not inferred)
- The release link map is operator input and is not authenticated (L10). A wrong but well-formed map that names another merged PR inside the target is accepted. Refuting it needs review, or a future signed source of the issue→PR relation.
- The raw exports, CI history and gate results reach the chain as operator-supplied files. The chain proves they are **mutually consistent and bound to one revision**. It does not prove that GitHub, Linear or CI produced them. That needs signed provenance (for example signed attestations from CI), and no contract defines a signer or a key today.
- The required-check inventory is operator-supplied per run (`--required-check`). A trusted source would be branch protection or a versioned contract file, and that is not decided yet.
- Missions exist only for `ready` issues. For a released (closed) issue, the mission row (M1/M2) covers an injected or stale mission. The canonical gates are always recomputed from the snapshot.
