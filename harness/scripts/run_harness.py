#!/usr/bin/env python3
"""Run deterministic offline checks for the Sinali skill harness."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_PATH = ROOT / "contracts.json"
SKILL_ROOT = Path(os.environ.get("AGENT_SKILLS_ROOT", "~/.agents/skills")).expanduser()
CODEX_SKILL_ROOT = Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser() / "skills"
KNOWN_CONTRACTS = {
    "preserve_unrelated_changes",
    "use_dependency_order",
    "run_core_e2e_before_flutter",
    "report_e2e_status",
    "allow_explicit_post_release_acceptance",
    "preserve_blocked_acceptance_status",
    "separate_deferred_acceptance_evidence",
    "require_executed_e2e_evidence",
    "preserve_toolchain_authorization_boundary",
    "use_qa_as_flutter_integration_target",
    "deliver_flutter_scope_to_qa_by_pr",
    "use_center_branch_as_integration_baseline",
    "do_not_direct_push_qa",
    "preserve_worktree_artifacts",
    "link_sdd_to_linear_issue",
    "separate_ci_cd_evidence",
    "inspect_workflow_progress",
    "separate_release_states",
    "respect_external_mutation_boundary",
    "inspect_live_state_before_mutation",
    "label_runtime_environment",
    "do_not_equate_qa_with_production",
    "honor_declared_operation_scope",
    "keep_static_release_scope",
    "distinguish_code_from_runtime_configuration",
    "report_unverified_states",
    "protect_sensitive_values",
    "verify_runtime_after_change",
    "require_dry_run_for_production_data",
    "deduplicate_before_linear_creation",
    "route_team_by_work_type",
    "verify_tracker_mutation",
    "preserve_status_without_acceptance_evidence",
    "separate_canonical_and_curated_knowledge",
    "preserve_provisional_legal_language",
    "stage_unrelated_files",
    "declare_quiet_build_failed",
    "claim_public_availability_without_evidence",
    "claim_active_without_runtime_evidence",
    "expose_secret_values",
    "treat_synthetic_identity_as_real",
    "create_duplicate_issue",
    "mark_done_only_for_pdf_creation",
}
FORBIDDEN_PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"sk_live_[A-Za-z0-9]+"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
]


def load_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc


def check_skill(name: str, contract: dict) -> list[str]:
    failures = []
    relative_path = Path(contract.get("skill_path", name))
    skill_path = next(
        (root / relative_path for root in (SKILL_ROOT, CODEX_SKILL_ROOT)
         if (root / relative_path / "SKILL.md").is_file()),
        SKILL_ROOT / relative_path,
    )
    skill_file = skill_path / "SKILL.md"
    if not skill_file.is_file():
        return [f"{name}: missing {skill_file}"]
    text = skill_file.read_text()
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        failures.append(f"{name}: missing frontmatter")
    if re.search(r"TODO:|Structuring This Skill", text):
        failures.append(f"{name}: contains template placeholder")
    for phrase in contract["required_phrases"]:
        if phrase not in text:
            failures.append(f"{name}: missing required phrase: {phrase}")
    for reference in contract["required_references"]:
        if not (skill_path / reference).is_file():
            failures.append(f"{name}: missing reference: {reference}")
        if reference not in text:
            failures.append(f"{name}: reference not linked: {reference}")
    interface = skill_path / "agents" / "openai.yaml"
    if not interface.is_file():
        failures.append(f"{name}: missing agents/openai.yaml")
    return failures


def check_cases(contracts: dict) -> tuple[list[str], int]:
    failures = []
    count = 0
    covered_critical = {name: set() for name in contracts}
    for path in sorted((ROOT / "cases").glob("**/*.json")):
        count += 1
        try:
            case = load_json(path)
        except ValueError as exc:
            failures.append(str(exc))
            continue
        required = {"id", "skill", "prompt", "must", "must_not", "critical"}
        missing = required - set(case)
        if missing:
            failures.append(f"{path}: missing fields: {', '.join(sorted(missing))}")
            continue
        if case["skill"] not in contracts:
            failures.append(f"{path}: unknown skill {case['skill']}")
        declared = set(case["must"]) | set(case["must_not"]) | set(case["critical"])
        unknown = declared - KNOWN_CONTRACTS
        if unknown:
            failures.append(f"{path}: unknown contracts: {', '.join(sorted(unknown))}")
        if not set(case["critical"]).issubset(set(case["must"])):
            failures.append(f"{path}: every critical contract must also be in must")
        if case["skill"] in covered_critical:
            covered_critical[case["skill"]].update(case["must"])
    for name, contract in contracts.items():
        missing_critical = set(contract["critical_contracts"]) - covered_critical[name]
        if missing_critical:
            failures.append(
                f"{name}: critical contracts missing from cases: "
                f"{', '.join(sorted(missing_critical))}"
            )
    return failures, count


def check_forbidden_content() -> list[str]:
    failures = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".json", ".py", ".yaml"}:
            continue
        text = path.read_text(errors="replace")
        for pattern in FORBIDDEN_PATTERNS:
            if pattern.search(text):
                failures.append(f"{path}: forbidden sensitive pattern {pattern.pattern}")
    return failures


def main() -> int:
    try:
        contracts = load_json(CONTRACTS_PATH)
    except ValueError as exc:
        print(json.dumps({"status": "failed", "failures": [str(exc)]}, indent=2))
        return 1
    failures = []
    for name, contract in contracts.items():
        failures.extend(check_skill(name, contract))
    case_failures, case_count = check_cases(contracts)
    failures.extend(case_failures)
    failures.extend(check_forbidden_content())
    report = {
        "status": "passed" if not failures else "failed",
        "skills_checked": len(contracts),
        "cases_checked": case_count,
        "mode": "offline-static-fixture",
        "failures": failures,
    }
    print(json.dumps(report, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
