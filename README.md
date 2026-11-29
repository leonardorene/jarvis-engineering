# Jarvis Engineering

Offline memory infrastructure and skill contract checks. Obsidian is the canonical source of project knowledge; vault contents, provider configuration, credentials, transcripts, backups and queue state do not belong in this repository.

## Included

- `memory-core/`: Python memory core, Codex and Claude hook adapters, and 22 isolated unit and subprocess tests. Set `JARVIS_VAULT` to the intended vault; never point tests at an operational vault.
- `harness/`: 11 existing static skill cases and contract checker. CI generates synthetic skill fixtures solely to verify checker and case structure. This does not validate live skills or model behavior.
- `orchestration/`: proposed v0.3.0 handoff, lifecycle, routing, quality, metrics and fallback contracts with offline validation. No agent dispatch or operational activation.
- `.github/workflows/offline.yml`: offline tests in CI. CI does not touch real vaults, providers, skills, or production systems.

The production integration runs separately on the local machine. Codex Stop persistence has been exercised in a real session; SessionEnd native execution and Claude cross-provider recovery remain unverified. The v0.2.1 installer fix is prepared below; activation remains an explicit local action. No credentials, operational vault, or skill deployment are included.

## Run

```sh
(cd memory-core && python3 -m unittest -v test_jarvis_memory)
fixture_dir=$(mktemp -d)
python3 harness/scripts/synthetic_skills.py "$fixture_dir"
AGENT_SKILLS_ROOT="$fixture_dir" CODEX_HOME="$fixture_dir/empty" python3 harness/scripts/run_harness.py
```

The core uses the standard library. Its default vault is `~/Documents/Obsidian Vault`; choose another location using `JARVIS_VAULT`. Never commit actual vault data.

## Distribution installer v0.2.1 candidate

`contracts/memory-policy.md` documents the portable adapter contract. The operational vault remains canonical. The installer changes only the memory core and provider hook entries. It preserves all unrelated Codex/Claude settings and does not move or copy skills. The four operational skills remain centralized at their current shared paths, including legacy compatibility links.

The v0.2.1 candidate preserves existing hook entry metadata (`matcher`, `statusMessage`, `additionalContextLimit`, and unknown fields), unrelated commands and command attributes during an upgrade. Identical target bytes are not rewritten. Rollback checks target and backup integrity before changing files, so later edits are not overwritten. Ambiguous duplicate Jarvis hooks stop installation. The published v0.2.0 tag remains unchanged; this branch does not install or publish v0.2.1 or v0.3.0.

Use an explicit target home. Inspect with `preflight` and `dry-run`, then run `install` and `verify`. Installation reports a backup path; `rollback --backup PATH` restores the exact pre-install files. The installer does not touch an operational home during its tests.

```sh
python3 installer/install.py preflight --home /path/to/home
python3 installer/install.py dry-run --home /path/to/home
python3 installer/install.py install --home /path/to/home
python3 installer/install.py verify --home /path/to/home
python3 installer/install.py rollback --home /path/to/home --backup /path/from/install
```

The Traycer integration evidence was supplied by the owner: automatic persistence of a decision, independent Traycer recovery, standalone Codex CLI recovery, preserved confirmed status, and no reported recovery write. The private decision, identifier, personal paths, transcripts, and vault contents are excluded. Native SessionEnd, cross-workspace scope routing, and real Claude interoperability remain open follow-ups.

See [`orchestration/README.md`](orchestration/README.md) for the v0.3.0 candidate's capability audit, contracts, evidence boundaries, routing and fallback procedure. Its tests use sanitized fixtures and do not establish live fallback or coordinator resumption.
