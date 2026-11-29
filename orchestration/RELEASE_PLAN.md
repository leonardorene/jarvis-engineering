# v0.3.0 release plan and acceptance

This branch is a review candidate. It does not activate anything in the operational installation.

| Stage | Acceptance | Current evidence | Status |
| --- | --- | --- | --- |
| Audit | Identify reusable Jarvis and native Traycer surfaces | v0.2.0 source and installed Traycer 1.5.4 CLI help; owner-reported live capabilities kept distinct | Done for design |
| v0.2.1 installer | Preserve existing hook metadata and skip identical writes | Isolated temporary-home upgrade, reinstall, rollback tests | Simulated pass |
| v0.3.0 contracts | Handoff, routing, lifecycle, gates, metrics and fallback documented | JSON schemas, deterministic validator, fixture tests | Implemented offline |
| Repository gates | Preserve 22 Memory Core tests and 11 harness cases; run contract tests | Local commands and CI workflow | Local pass; CI pending branch publication |
| Native return | Delegate with reply thread; coordinator resumes after verified result | CLI surface identified only | Not run |
| Native fallback | Stop, checkpoint, transfer owner, resume on new model | Contract and fixture gate only | Not run |
| Operational activation | Review candidate, choose isolated window, verify active agents unaffected | No activation performed | Pending owner decision |

Before a v0.2.1 tag: review the installer diff, run offline CI on a branch, test dry-run and upgrade against a sanitized copy of the intended provider configuration, and publish the release separately. Before a v0.3.0 tag: review schemas and policy, run offline CI, then conduct a controlled native return/fallback drill outside active Sinali work if live capability claims are required. Do not infer completion of those drills from the fixture tests. Any installation into an operational home is a separate action and is excluded from this branch's development scope.
