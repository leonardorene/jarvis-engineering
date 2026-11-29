# Return drills — 2026-11-29 (sanitized)

Two native return drills, Traycer 1.5.4, Copilot coordinator (`claude-sonnet-5.5`, medium) and one Copilot executor per run (`claude-haiku-5.5`, low). Synthetic repo: one file `calc.py` with `add()` returning `a - b`, one `unittest` expecting `add(2, 3) == 5`, base commit `8fd5da7`. Agent IDs are replaced by role labels; no transcripts, paths outside `/tmp/jarvis-drill`, or credentials are included. Original unsanitized evidence is retained by the operator and is not in this repository.

| | Run 1 | Run 2 |
| --- | --- | --- |
| Executor workspace | `folderless` | `--cwd /tmp/jarvis-drill` (native CLI) |
| Delegation | one `agent send --expect-reply` | same, identical prompt |
| Automatic return | Observed: the reply started a coordinator turn with no human prompt | Observed, same way |
| Task result | **FAIL** — executor reported its edit to `calc.py` was refused; file unchanged (`sha256` `e1a89402…`), test failed | **PASS** — `a - b` → `a + b`; `sha256` `ba1a531f…` matches the executor's report; `unittest` OK |
| Coordinator verification | `git status`, `sha256sum`, `unittest` rerun | same, plus `validate.py execution` and `handoff` |
| Checkpoint record `sha256` (pre-delegation, before sanitizing) | `51bbe55d…` | `9b91e3a5…` |

Files: `run1-checkpoint.json`, `run2-checkpoint.json`, `run2-result.json` (built by the coordinator after its own verification), `route-copilot-defer.json`. Run 1 has no result record because its acceptance failed; a success-shaped record would misrepresent it.

## Reproduce the validation (offline)

```
python3 orchestration/validate.py execution orchestration/evidence/return-drill-2026-11-29/run2-result.json
python3 orchestration/validate.py handoff orchestration/evidence/return-drill-2026-11-29/run2-checkpoint.json orchestration/evidence/return-drill-2026-11-29/run2-result.json
```

`test_evidence_records_validate` runs these. This shows record validity only; it does not replay the live delegation.

## Workspace association

The `traycer_create_agent` MCP tool rejected a path-based `workspace` object in this session; `folderless` was accepted. The native CLI bound the executor to the repo:

```
traycer agent create --surface gui --harness copilot --model claude-haiku-5.5 \
  --reasoning-effort low --cwd /tmp/jarvis-drill --permission-mode full_access --json
```

`--cwd` sets the primary working directory, `--workspace-path` adds accessible paths, `--workspace-entry` makes an exact binding. `/tmp/jarvis-drill` was not in the epic's workspace list but was writable. Run 2 succeeded with `--cwd`.

## Hypothesis, not proven cause

`folderless` is the **hypothesis** for run 1's refused edit. Only the workspace binding changed between runs (same model, prompt, repo); the refusal reason was not captured. Two samples cannot exclude nondeterminism or a transient permission issue.

## Not measured (`null`)

Tokens, cost, quota consumption, and latency beyond roughly one minute from send to reply. The operator reported 319/1500 AIC used as a manual observation; it is neither telemetry nor an availability check. Copilot rate limits return `unsupported_provider`, so route admission stays `defer` by policy; each run proceeded on explicit owner authorization.
