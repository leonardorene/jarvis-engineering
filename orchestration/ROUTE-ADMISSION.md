# Route admission (increment A)

`jarvis route REGISTRY --mission MISSION.json --context CONTEXT.json [--event-mission ID]` calls `providers.admission`. It decides `admit` or `defer` for one canonical mission and never dispatches an agent. Every unknown, stale, malformed or conflicting input defers. Tests are in `tests/test_route_matrix.py` (rows below) and `tests/test_route_admission.py`.

## Inputs

| Input | Source | Trusted for |
| --- | --- | --- |
| Mission | v0.5 planner (`contracts/mission.schema.json`) | `mission_id`, `scope`, `complexity.level` (minimum tier and reasoning) |
| Context | operator, `contracts/route-context.schema.json`; **not authenticated** | required capabilities, ownership claims, per-candidate observation (agent, capabilities, workspace) |
| Registry | provider records (`contracts/provider.schema.json`, `check_record`) | auth, availability, quota, auto-routing, models |

**Binding:**
- `context.task_id` must equal `mission.mission_id`.
- `context.mission_digest` must equal `providers.mission_digest(mission)`, the `sha256:` of canonical JSON. A mission edited after the context was prepared therefore defers.
- The context schema forbids unknown fields at every level, so an `admitted: true` or `force` key is refused, not ignored.

## Per-candidate rules
A model is a candidate when its tier is at least `complexity_to_tier[mission.complexity.level]`. It is admitted only if all of the following hold:
- **Observation:** a context observation exists for exactly this `(provider, model)` and is fresh (`source_ref`, aware `checked_at <= now < valid_until`). A stale observation also makes `capabilities_supported` and `workspace_authorized` false in the route record.
- **Capabilities:** every `required_capabilities` entry is `true`. `false` and `null` (unknown) defer that candidate only; any other value rejects the context.
- **Workspace:**
  - `authorized: true`;
  - `permissions` contains `read` and `write`;
  - `scopes` equals the mission scopes as a set of **full normalized strings** (`norm_scope`: `posixpath.normpath`, no leading/trailing `/`, case-folded). Order, `./`, `a/../b`, duplicate or leading/trailing slashes and case do not matter. Globs are compared literally, so `docs/*` ≠ `docs/[a]`;
  - a `worktree` is declared.
- **Ownership:**
  - The ownership observation must be fresh.
  - No claim by **another** agent may overlap a mission scope. Overlap is conservative and works on normalized scopes. It covers equal paths, either path inside the other, a glob (`* ? [ {`) whose literal prefix is a prefix of the other side, the repository root, and any scope that escapes the repository (`../…`, fail closed). `docs/booking` does not overlap `docs/bookings`. The glob literal prefix is used only here, never for equality.
  - No other agent's claim may name the same worktree (compared after `normpath` and case folding: `/wt/./a` = `/wt/a`).
- **Provider:**
  - `routing.auto_enabled`;
  - `auth` must be `authenticated`, observed as `telemetry_fresh` and not in the future. Its age may not exceed the quota observation's freshness window (`quota.valid_until − quota.checked_at`).
  - Availability and quota must be usable and fresh telemetry. Cached, operator-observed, expired and future-dated observations are all refused.
  - Quota `used_percent ≤ 80` (the 20% reserve).
- **Reasoning:** the model offers a reasoning level at or above the mission complexity.
- **Record:** the route record must pass `validate('route')`.

**Selection:** the lowest sufficient tier is chosen, then provider name, then model name. `mode` is the provider mode (`normal`/`degraded`/…) from `provider_modes`.

The registry must also have unique providers and unique `(provider, model)` pairs. A context observation for a model not in the registry, or a duplicate observation, rejects the context.

## Matrix (44 rows, local run 2026-11-30, all pass)

| ID | Invariant | Mutation | Expected |
| --- | --- | --- | --- |
| OK1 | Lowest sufficient tier admitted; every route record validates | none | admit `a`, mode `normal` |
| OK2 | CLI with mission + context admits and records `routing.decided` with its `why` | none (real clock) | admit, event for the mission |
| OK3 | A recorded defer carries its reason | mission edited after the context | event `defer` with `why` naming the digest mismatch |
| B1 | Context required | context absent / `jarvis.route(registry)` only | defer |
| B2 | Canonical mission required and valid | mission absent; mission without `scope` | defer |
| B3 | Context bound to the mission id | `task_id` of another mission | defer |
| B4 | Context bound to the mission content | objective edited after the digest | defer |
| B5 | Context has the canonical shape (8 subcases) | version, extra keys (root, candidate, workspace), naive time, claims not a list, permissions bool, no worktree | defer `route context:` |
| B6 | Observations name registry models, once each | unknown model; duplicate observation | defer |
| B7 | Required capabilities non-empty and unique | `[]`; duplicate | defer |
| C1 | Unsupported capability falls back to a higher tier | `a` code_edit false | admit `b` |
| C2 | Unknown capability defers the candidate | `null` | defer |
| C3 | Missing capability; non-boolean value | `{}`; `"yes"` | defer |
| W1 | Workspace authorized | `authorized: false` | defer |
| W2 | Write permission | `['read']` | defer |
| W3 | Authorized scopes equal mission scopes | extra scope | defer |
| W4 | Scope order and spelling are not differences | `['./src/b/', 'src/a']` vs `['src/a', 'src/b']` | admit |
| W5 | Glob scopes compare as full strings, not by literal prefix | mission `docs/*`; authorized `docs/[a]`, `docs/?`, `docs/*.md`, `docs/**` (`./docs//*` admits) | defer |
| O1 | Another agent's claim on the same scope | same path | defer |
| O2 | Nested paths overlap both ways | child, parent | defer |
| O3 | Globs overlap | mission `docs/*` vs claim `docs/runbook`; claim `parent/**`; claim `*` | defer |
| O4 | Spelling variants overlap | `./x`, upper case, trailing `/`, `//` | defer |
| O5 | Own claim, disjoint and sibling-prefix claims do not block | own scope, `unrelated/area`, `scope+s` | admit |
| O6 | Worktree claimed by another agent | `/wt/a/` | defer |
| O7 | Ownership observation fresh | expired; future `checked_at` | defer |
| O8 | Absolute claim overlaps the relative scope | `/backend/core/booking` vs `backend/core/booking` | defer |
| O9 | `..` segments are normalized before overlap | `backend/x/../core/booking` | defer |
| O10 | Worktree spelling variants collide | `/wt/./a`, `/wt//a`, `/wt/b/../a`, `/WT/A` vs `/wt/a` | defer |
| O11 | A scope escaping the repository fails closed | claim `../elsewhere` | defer |
| P1 | Auth state and origin | unauthenticated; cached origin | defer |
| P2 | Auth not stale, not future | checked months ago; checked in the future | defer |
| P3 | Availability usable and not future-dated | unavailable; future `checked_at` | defer |
| P4 | 20% reserve boundary | 80% admit; 81% defer; exhausted defer | as stated |
| P5 | Quota fresh telemetry | cached; expired | defer |
| P6 | Auto routing enabled | `auto_enabled: false` | defer |
| T1 | Candidate observation fresh; stale observation does not mark workspace/capabilities ok | future; expired | defer, both flags false |
| T2 | No observation for a candidate | `a` unobserved | `a` deferred, `b` admitted |
| T3 | Clock must be timezone-aware | naive `now` | defer |
| R1 | Unique models and providers | duplicate `(a, a-m)`; duplicate provider `a` | defer |
| R2 | Mission complexity sets the tier | `medium` → `b` with reasoning `medium`; `high` → none | admit `b`; defer |
| R3 | Reasoning level available | tier-`medium` model offers only `low` | defer |
| R4 | Deterministic order | two `low` candidates | provider-name order |
| R5 | Invalid registry record blocks | invalid quota state | `invalid_registry` |
| X1 | CLI: unreadable mission/context defer with reason; unreadable registry exits 1; event mission must match | broken JSON, missing file, wrong `--event-mission` | defer / exit 1 / SystemExit |

**Mutation check:** each guard below was disabled in a scratch copy, and every mutant was caught:
- auth window
- glob overlap
- `./` normalization
- case folding
- worktree claim
- duplicate models
- context schema
- scope set equality
- write permission
- unknown candidate
- stale observation gating the workspace
- ownership freshness
- fixup `0d797e6`+1: equality by glob prefix (4 failures), leading `/` (1), scope `normpath` (5), worktree `normpath` (3), `..` fail-closed (1)

## Review of the Codex checkpoint `25c8e19` (read-only, before these changes)
Confirmed by reproduction. Each case below was admitted before the fix unless noted:

| Severity | Finding |
| --- | --- |
| P1 | Auth observed 11 months earlier (no age bound on `auth.checked_at`). |
| P1 | Mission scope `docs/*` with another agent's claim on `docs/runbook`. Globs were compared as literal strings. |
| P1 | Claims written `./scope` or in a different case. No normalization. |
| P2 | Duplicate `(provider, model)` in the registry. The first observation silently applied. |
| P2 | Context without a schema: extra keys (e.g. `admitted: true`) and observations for unknown models accepted silently. |
| P3 | A stale candidate observation still produced `workspace_authorized: true` in the route record (the decision was defer). |
| P3 | Scope order difference (`['b', 'a']` vs `['a', 'b']`) deferred as unauthorized. |
| P3 | Every context error collapsed into the single reason `admission context invalid`. |

Other gaps:
- There was no worktree or permission-level model (`permissions: true`).
- CLI tracebacks on unreadable mission or context.
- `mode` was the constant `admission` instead of the provider mode.

All of these are fixed in the commits after `25c8e19`.

## Semantics confirmed before approval
- **Claim-owner identity is not trustworthy.** Both `ownership.claims[].agent` and the candidate's `agent` come from the same unauthenticated context. A candidate that declares the claim holder's `agent` is treated as that owner, and the claim is skipped (`providers.admission`, `if claim['agent'] == agent: continue`). Only an authenticated agent identity, such as a host-signed claim registry, would close this, and that is out of v1.0 scope. Treat ownership admission as a consistency check against honest declarations, not as an access control.
- **Temporal validity of telemetry:** all times must be timezone-aware, and a naive or malformed time defers.
  - Context observations, plus provider `availability` and `quota`: fresh while `checked_at <= now < valid_until`. Provider entries must also have origin `telemetry_fresh`, so `cached` and `operator_observed` defer.
  - Provider `auth`: origin `telemetry_fresh`, `checked_at <= now`, and age `now - checked_at` no greater than the quota observation's own window (`valid_until - checked_at`).
  - No absolute maximum age exists. Validity is declared by the observer, so "fresh" means unexpired, not recent.

## CLI migration (legacy → v1.0)
| Legacy call | v1.0 behaviour | Migrate to |
|---|---|---|
| `jarvis route REG --complexity low` | argparse exit 2 (unknown argument) | `jarvis route REG --mission MISSION.json --context CONTEXT.json`. The tier comes from the mission's complexity |
| `jarvis route REG --mission <ID>` | ID read as a file path → exit 0, `defer`, `mission unreadable: FileNotFoundError`, no event | `--mission MISSION.json`, plus `--event-mission <ID>` to record `routing.decided` (it must equal `mission_id`) |
| `jarvis.route(recs, 'low')` (Python) | always `defer` (no mission or context) | `jarvis.route(recs, mission=..., context=...)`, or `providers.select(recs, complexity)` for provider-health-only selection |
| `jarvis route REG` with an invalid registry | unchanged: `invalid_registry`, exit 1, no event | — |

The context's `mission_digest` is `providers.mission_digest(mission)`. Recompute it after any mission edit, or the route defers.

## Limits (not inferred)
- **"Fresh" means not expired, not recent.** An observation is accepted while `checked_at <= now < valid_until`, whatever its age. There is no `max_observation_age`, so a year-old context observation valid for another year is admitted. Likewise, auth age is bounded only by the quota's own freshness window, which a long quota window inflates.
- **Agent spoofing bypasses ownership.** Claims by the candidate's own `agent` are not conflicts, and the context is unauthenticated. Setting the candidate's `agent` to the claim holder therefore defeats the ownership check. Only an authenticated agent identity would close this.
- **Legacy CLI break.**
  - `jarvis route … --complexity low` now exits 2 (unknown argument).
  - `--mission <ID>` is now read as a file path, so a bare ID defers with `mission unreadable: FileNotFoundError` and records no event. `--event-mission <ID>` replaces it.
  - `jarvis.route(recs, 'low')` (no mission or context) always defers.
- The context is operator input and is not authenticated. Agents, capabilities, permissions and claims are declarations. Admission proves they are consistent with the mission and fresh, not that they are true.
- Independent review roles (`mission.roles` reviewer `independent_of`) are not enforced here, because admission selects one executor.
- Conservation mode (operator-observed quota) is never admitted by `jarvis route`. It remains `providers.select(..., operator_authorized=True)`.
