# Sinali skill harness

Fixture-based checks for the three reusable Sinali skills:

- `sinali-release-engineering`
- `sinali-production-operations`
- `sinali-knowledge-tracker`

The harness is deterministic and offline. It resolves skills from `~/.agents/skills` first; paths in `contracts.json` are relative to the skill root. For an existing Codex-only skill that is not present in the shared root, it reads the installed skill from `$CODEX_HOME/skills` (default `~/.codex/skills`) without copying it. Set `AGENT_SKILLS_ROOT` and `CODEX_HOME` to override these locations. It validates skill structure, required safety language, reference links, and behavioral case contracts. It does not invoke an LLM, connect to production, access Linear, or mutate repositories.

## Run

From the Sinali workspace:

```bash
python3 dev/sinali-skill-harness/scripts/run_harness.py
```

The command exits nonzero when a structural or contract check fails and prints a JSON report suitable for CI artifacts.

## Adding a case

Add a JSON file under `cases/<skill>/`. Each case contains:

```json
{
  "id": "unique-case-id",
  "skill": "sinali-production-operations",
  "prompt": "A realistic user request.",
  "must": ["inspect_live_state_before_mutation"],
  "must_not": ["expose_secret_values"],
  "critical": ["inspect_live_state_before_mutation"]
}
```

This initial harness checks that cases are complete, that each declared contract maps to a known behavior, and that every skill's `critical_contracts` appears in at least one case's `must` list. A future model-runner can consume the same cases and score responses using the `must`, `must_not`, and `critical` fields.

## Safety contract

Fixture cases must remain sanitized. Do not add credentials, private keys, personal data, live tokens, production environment values, or real fiscal identity data.
