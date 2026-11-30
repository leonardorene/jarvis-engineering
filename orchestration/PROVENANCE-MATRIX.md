# Release provenance matrix

The chain below is **one end-to-end contract**: the release is ready only if every link holds, and breaking any single link makes it `ready: false` with a named reason. Rules and inputs: [RELEASE-READINESS.md](RELEASE-READINESS.md).

```
raw tracker export + gh PR export (mergeCommit)       adapters.PR_FIELDS, contracts.normalize_pr
  -> snapshot (+ --repositories)                      contracts.build_snapshot
  -> analysis / mission (+ snapshot_digest)           pipeline.analyze, pipeline.assess_all
  -> release readiness (revision, CI, gates)          proactive.release_readiness
  -> local git (object exists, merge ancestry)        read-only
```

The tests are in `tests/test_provenance_matrix.py`; each test name starts with its row id. Each row builds the whole chain from the raw fixtures against a temporary git repository (base → feature merged with `--no-ff` → target, plus an unmerged side commit). It then mutates **one** stage. Rows OK1/OK2 prove that the unmutated chain is ready, both in-process and through the three CLIs, so each negative is caused by its own mutation.

Status: **57/57 pass** (2026-11-30, local run; not CI).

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
| M3 | Spec-required gate from the tracker is enforced end to end | issue spec → assessment | SNL-1 without `e2e`, then with it | gate e2e not passed / ready | pass |
| I1 | Canceled is not completed | snapshot | tracker `statusType: canceled` | issue canceled | pass |
| I2 | Required issue must exist | analysis + snapshot | issue removed from export | unknown issue | pass |
| I3 | Evidence is per issue; another issue's evidence does not count | evidence key | evidence keyed to SNL-13 | gate unit not passed | pass |
| I4 | An empty release is not ready | operator | `required = []` | no required issues | pass |
| P1 | Merge must be proven by a merged PR | snapshot PR `state` | PR `OPEN` | no merged PR linked | pass |
| P2 | The PR must link this issue | PR `issue_refs` | PR retitled to SNL-11 | no merged PR linked | pass |
| P3 | The merge commit must be in the export | `mergeCommit.oid` | field removed | merge commit not in snapshot | pass |
| P4 | Merge commit must be contained in the target | `git merge-base --is-ancestor` | side commit as merge oid | not contained in target | pass |
| P5 | Merge commit must exist in the repository | git | nonexistent oid | ancestry check failed | pass |
| P6 | Merge commit must be a full SHA | regex | 12-char oid | merge commit not in snapshot as full SHA | pass |
| P7 | Repository path is required to verify | `--repositories` | none given | ancestry not verifiable | pass |
| P8 | **Every** merged linked PR must be in the target | git | second merged PR outside target | PR #98 not contained | pass |
| R1 | Target revision is mandatory | operator | none | not declared | pass |
| R2 | Target must be immutable | regex | `main`, `HEAD`, short, uppercase | not an immutable full SHA | pass |
| R3 | Target must exist in the repository | `git cat-file -e` | unknown SHA (CI/gates moved with it) | target not found | pass |
| R4 | Swapping the target to an unmerged line fails even if CI/gates follow it | git | target = side commit | merge not contained | pass |
| C1 | Required checks come from an explicit inventory | operator | inventory absent | not declared | pass |
| C2 | Each required check must have run | CI | `lint` missing | no run on target | pass |
| C3 | Runs on other SHAs never count | CI `sha` | `lint` only on side SHA | no run on target | pass |
| C4 | A later pass on another SHA does not mask a failure on the target | CI | fail on target, pass on side | `ci unit: fail` | pass |
| C5 | Invalid timestamps are rejected | `ci_time` | text, impossible date, bool, None, NaN | timestamp invalid | pass |
| C6 | Naive (offset-less) timestamps are ambiguous | `ci_time` | `2026-11-30T12:01:00` | timestamp invalid or without UTC offset | pass |
| C7 | Order is UTC-chronological, not lexicographic | `ci_time` | `10:00-03:00` (13:00Z) fail vs 12:30Z pass; then a 13:00:01Z pass | `ci unit: fail`, then ready | pass |
| C8 | Same instant, different verdicts is ambiguous | CI | `12:00Z` pass vs `09:00-03:00` fail | conflicting runs | pass |
| C9 | A failing non-required check on the target blocks | CI | `docs` failing | `ci docs (not required): fail` | pass |
| C10 | Absent or malformed CI is reported, not raised | CI | `[]`, dict, `['x']` | no CI / not a list / malformed | pass |
| G1 | Every canonical gate must pass | evidence | no gates | gate unit not passed | pass |
| G2 | Gates are bound to the target | evidence `revision` | gate on side SHA | passed on another revision | pass |
| G3 | Legacy unbound gate is read, never accepted | evidence | `"pass"` string | not bound to a revision | pass |
| G4 | A weaker declared profile cannot drop canonical gates | canonical set | `contract_only` with only `contract` | gate unit not passed | pass |
| G5 | A stronger declared profile adds gates | quality policy | `integration` | gate integration not passed | pass |
| G6 | Unknown declared profile blocks | quality policy | `made_up` | declared profile unknown | pass |
| G7 | Caller booleans are not evidence | snapshot | issue started, PR open, `completed/merged: true`, analysis says closed | not completed + no merged PR | pass |
| U1 | One record per issue id: a duplicate can't let the favourable record win | snapshot `issues` | raw export: SNL-12 canceled **then** completed (digest matches) | duplicate issue id | pass |
| U2 | Same, independent of order | snapshot `issues` | completed then canceled | duplicate issue id | pass |
| U3 | Ids compare case-insensitively | snapshot `issues` | `snl-12` canceled next to `SNL-12` | duplicate issue id | pass |
| U4 | One record per (repo, number) PR | snapshot `pull_requests` | PR #12 merged + PR #12 open | duplicate pull request o/r#12 | pass |
| U5 | PR numbers compare as text | snapshot `pull_requests` | `12` and `"12"` (hand-built snapshot, analysed, digest matches) | duplicate pull request o/r#12 | pass |
| U6 | Same number in another repo is a different PR (no false positive) | `(repo, number)` | o/r#12 + o/other#12 | no uniqueness reason | pass |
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

## Uniqueness rule
Readiness checks uniqueness on the presented snapshot, after the digest matches and before any completion or merge decision. A duplicate issue id or `(repo, number)` makes the snapshot ambiguous. Readiness then reports it and takes no completion, merge or gate decision from that snapshot, so the result is `ready: false`. `build_snapshot`/`analyze` are unchanged, so legacy snapshots are still read. They simply cannot be released while ambiguous.

## Trust boundaries that remain (blocked, not inferred)
- The raw exports, CI history and gate results reach the chain as operator-supplied files. The chain proves they are **mutually consistent and bound to one revision**. It does not prove that GitHub, Linear or CI produced them. That needs signed provenance (for example signed attestations from CI), and no contract defines a signer or a key today.
- The required-check inventory is operator-supplied per run (`--required-check`). A trusted source would be branch protection or a versioned contract file, and that is not decided yet.
- Missions exist only for `ready` issues. For a released (closed) issue, the mission row (M1/M2) covers an injected or stale mission. The canonical gates are always recomputed from the snapshot.
