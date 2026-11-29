# Jarvis Engineering

Offline memory infrastructure and skill contract checks. Obsidian is the canonical source of project knowledge; vault contents, provider configuration, credentials, transcripts, backups and queue state do not belong in this repository.

## Included

- `memory-core/`: Python memory core, Codex and Claude hook adapters, and 21 isolated unit and subprocess tests. Set `JARVIS_VAULT` to the intended vault; never point tests at an operational vault.
- `harness/`: 11 existing static skill cases and contract checker. CI generates synthetic skill fixtures solely to verify checker and case structure. This does not validate live skills or model behavior.
- `.github/workflows/offline.yml`: offline tests in CI. CI does not touch real vaults, providers, skills, or production systems.

The production integration runs separately on the local machine. Codex Stop persistence has been exercised in a real session; SessionEnd native execution and Claude cross-provider recovery remain unverified. No installer, credential, global hook configuration or skill deployment is included in this release. Rollback and operational activation remain local procedures; see your local configuration and private backups.

## Run

```sh
(cd memory-core && python3 -m unittest -v test_jarvis_memory)
fixture_dir=$(mktemp -d)
python3 harness/scripts/synthetic_skills.py "$fixture_dir"
AGENT_SKILLS_ROOT="$fixture_dir" CODEX_HOME="$fixture_dir/empty" python3 harness/scripts/run_harness.py
```

The core uses the standard library. Its default vault is `~/Documents/Obsidian Vault`; choose another location using `JARVIS_VAULT`. Never commit actual vault data.
