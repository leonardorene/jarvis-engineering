"""Evidence gate for a reviewed, isolated test run. No native promotion.

Verifies exact coverage, revision, environment, test identity, actual artifact
bytes and independent review. Provenance must be attested by a trusted
controller outside this module; hashes alone do not prove test semantics.
"""
from datetime import datetime, timezone
import re
from providers import _aware

SHA = re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}")
HEX = re.compile(r"[a-f0-9]{64}")


def _text(v):
    return isinstance(v, str) and bool(v.strip()) and v == v.strip()


def _index(rows, key):
    if not isinstance(rows, list):
        raise ValueError("invalid evidence rows")
    out = {}
    for row in rows:
        if not isinstance(row, dict) or not _text(row.get(key)) or row[key] in out:
            raise ValueError("missing or duplicate evidence identity")
        out[row[key]] = row
    return out


def assess(requirements, evidence, *, revision, environment, executor, verify, now=None):
    """Return offline acceptance only when every required criterion is evidenced.

    verify(manifest) must inspect bytes at the anchored evidence root and raise
    on failure. Required test IDs cannot be silently waived or N/A.
    """
    def result(reasons):
        return {"verdict": "PASS" if not reasons else "BLOCKED", "reasons": sorted(set(reasons)),
                "proof_class": "offline", "authorizes_execution": False}
    now = datetime.now(timezone.utc) if now is None else now
    try:
        if (not isinstance(revision, str) or not SHA.fullmatch(revision)
                or not _text(environment) or not _text(executor)
                or not isinstance(evidence, dict) or not isinstance(now, datetime) or now.tzinfo is None):
            raise ValueError("invalid gate binding")
        if (evidence.get("source") != "trusted_offline_fixture" or evidence.get("revision") != revision
                or evidence.get("environment") != environment or evidence.get("executor") != executor):
            return result(["evidence_identity_or_provenance_mismatch"])
        required = _index(requirements, "criterion")
        rows = _index(evidence.get("criteria"), "criterion")
        if not required:
            raise ValueError("empty required matrix")
        reasons = []
        if set(required) != set(rows):
            reasons.append("criterion_coverage_mismatch")
        collected = evidence.get("collected_ids")
        executed = _index(evidence.get("executed"), "id")
        if (not isinstance(collected, list) or not all(_text(x) for x in collected)
                or len(collected) != len(set(collected))):
            raise ValueError("invalid collected identities")
        if evidence.get("suite_verdict") != "PASS" or evidence.get("exit_code") != 0 or type(evidence.get("exit_code")) is not int:
            reasons.append("suite_not_passed")
        def artifact(ref):
            if (not isinstance(ref, dict) or not ref
                    or any(not _text(path) or not isinstance(value, str) or not HEX.fullmatch(value)
                           for path, value in ref.items())):
                raise ValueError("missing artifact digest")
            verify(ref)
        artifact(evidence.get("run_manifest"))
        for ident, requirement in required.items():
            tests = requirement.get("tests")
            if (not isinstance(tests, list) or not tests or not all(_text(t) for t in tests)
                    or len(tests) != len(set(tests)) or not _text(requirement.get("invariant"))
                    or type(requirement.get("mutation_required")) is not bool):
                raise ValueError("invalid criterion requirement")
            row = rows.get(ident, {})
            if row.get("invariant") != requirement["invariant"] or row.get("status") != "passed":
                reasons.append("criterion_not_passed:" + ident)
            if row.get("tests") != tests:
                reasons.append("criterion_test_binding_mismatch:" + ident)
            for tid in tests:
                case = executed.get(tid, {})
                count = case.get("assertions_executed")
                if (tid not in collected or case.get("status") != "passed"
                        or type(count) is not int or count < 1):
                    reasons.append("required_test_not_proven:" + tid)
            if requirement["mutation_required"]:
                m = row.get("mutation", {})
                if (not isinstance(m, dict) or m.get("invariant") != requirement["invariant"]
                        or m.get("base_revision") != revision or m.get("environment") != environment
                        or m.get("control") != "PASS" or m.get("mutant") != "FAIL"
                        or m.get("failure_kind") != "expected_behavioral_contraproof"
                        or m.get("test_id") not in tests or not HEX.fullmatch(str(m.get("mutant_digest", "")))):
                    reasons.append("behavioral_mutation_not_proven:" + ident)
                else:
                    artifact(m.get("manifest"))
        review = evidence.get("review")
        if (not isinstance(review, dict) or not _text(review.get("reviewer"))
                or review.get("reviewer") == executor or review.get("status") != "passed"
                or review.get("revision") != revision or review.get("environment") != environment):
            reasons.append("independent_review_missing")
        else:
            start, until = _aware(review.get("checked_at")), _aware(review.get("valid_until"))
            if start is None or until is None or not start <= now < until:
                reasons.append("review_stale")
            artifact(review.get("manifest"))
        return result(reasons)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError):
        return result(["evidence_invalid_or_artifact_unverifiable"])
