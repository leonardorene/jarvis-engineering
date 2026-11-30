# Release readiness: revision-bound evidence

`proactive.release_readiness(analysis, required, ci, evidence, revision)` reports `ready: true` only when all release evidence is bound to **one immutable target revision**. Anything missing, malformed, divergent or legacy fails closed with a reason.

## Target revision
- `revision` must be a full lowercase commit object id (40-hex SHA-1 or 64-hex SHA-256). Branch names, tags, short SHAs and uppercase forms are rejected, because they are mutable or ambiguous.
- No revision → `target revision not declared`.

## Per required issue
```json
{"SNL-1": {"completed": true, "state_type": "completed", "merged": true,
           "merge_commit": "<full sha, optional>", "revision": "<target sha>",
           "profile": "service_logic",
           "gates": {"unit": {"status": "pass", "revision": "<target sha>"}}}}
```
- The issue must be `closed` in the v0.5 analysis and `completed: true`. A canceled issue (`state_type` other than `completed`, or `canceled: true`) is rejected.
- `merged: true` is required. `revision` is the release revision at which the completion and merge were verified, which means the target contains the merge. It must equal the target. If `merge_commit` is present, it must be a full SHA.
- Every gate of the declared `contracts/quality-policy.json` profile must be `{"status": "pass", "revision": <target>}`. A gate that passed on another revision does not count.

## CI
- Entries are `{"name", "status", "at", "sha"}`. Only runs whose `sha` equals the target count. For each check, the latest run on the target decides.
- Every check name that appears anywhere in the history needs a passing run on the target. A check seen only on older or other SHAs reports `ci <name>: no run on target revision`, so a stale failure cannot silently disappear. A later pass on another SHA does not mask a failure on the target.
- Empty history → `no CI results`.

## Compatibility
Legacy evidence is still read without errors: bare `"pass"` gate strings, issue evidence without `revision`, and CI runs without `sha`. It is never accepted as ready. Instead it produces explicit reasons such as `gate X not bound to a revision`, `evidence not bound to a revision` or `no run on target revision`. The result now also carries `revision`.

## CLI
`proactive.py ANALYSIS --ci CI.json --evidence EVIDENCE.json --release-required SNL-1 --revision <sha>`

## Limits
The evidence is still supplied by the caller. This module checks that the evidence is internally consistent and bound to one revision. It does not query Git, CI or Linear to prove that the merge is an ancestor of the revision, or that the runs really happened.
