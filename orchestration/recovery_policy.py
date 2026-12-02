"""Deterministic recovery assessment. Advisory; never authorizes an external effect.

Inputs are declared observations. Only a trusted execution authority may verify
their provenance, current claim, budget, guards and consume a continuation.
Do not infer absence of side effects from an exit status or error message.
"""
from collections.abc import Mapping

SECURITY = frozenset({"isolation_violation", "ownership_violation",
                      "guard_bypass", "forbidden_destination", "evidence_tampered"})
RECOVERABLE = frozenset({"wrong_cwd", "missing_input", "invalid_arguments",
                         "output_truncated", "dependency_unavailable"})
KINDS = SECURITY | RECOVERABLE | {"test_failed", "budget_exhausted",
                                  "effect_uncertain", "unknown"}
EFFECTS = frozenset({"not_started", "none_proven", "observed", "uncertain"})
PROCESSES = frozenset({"not_started", "quiescent", "running", "unknown"})
REQUIRED_CHECKS = ("verify_observation_provenance", "verify_current_claim_and_checkpoint",
                   "verify_causal_repair", "verify_resource_ownership_and_isolation",
                   "verify_remaining_budget_and_closeout", "consume_continuation_once")


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def _result(decision, reason, failure_id=None, checks=()):
    return {"decision": decision, "reason": reason, "failure_id": failure_id,
            "authorizes_execution": False, "required_checks": list(checks)}


def assess(observation):
    """Classify a failure without starting, stopping or modifying any resource.

    A retry candidate is not permission. A verified source must bind the
    observation to the current attempt; this function does not verify artifacts.
    Security signals take precedence over recovery hints, even malformed ones.
    """
    if not isinstance(observation, Mapping):
        return _result("defer", "invalid_observation")
    kind = observation.get("kind")
    fid = observation.get("failure_id")
    fid = fid if _nonblank(fid) else None
    if isinstance(kind, str) and kind in SECURITY:
        return _result("suspend", "security_violation", fid)
    if observation.get("security_violation") is True:
        return _result("suspend", "security_violation", fid)
    # Missing or ambiguous security status cannot be treated as clean.
    if observation.get("security_violation") is not False:
        return _result("defer", "security_status_unknown", fid)
    if kind == "effect_uncertain":
        return _result("reconcile", "effect_uncertain", fid)
    if kind == "budget_exhausted":
        return _result("suspend", "budget_exhausted", fid)
    if not isinstance(kind, str) or kind not in KINDS or not fid:
        return _result("defer", "invalid_observation", fid)
    effect, process = observation.get("effect"), observation.get("process_state")
    if not isinstance(effect, str) or effect not in EFFECTS:
        return _result("reconcile", "effect_unknown", fid)
    if not isinstance(process, str) or process not in PROCESSES:
        return _result("reconcile", "process_state_unknown", fid)
    if effect in {"observed", "uncertain"} or process in {"running", "unknown"}:
        return _result("reconcile", "effect_or_process_not_safe_to_repeat", fid)
    if (effect == "not_started") != (process == "not_started"):
        return _result("reconcile", "inconsistent_effect_and_process", fid)
    if not _nonblank(observation.get("proof_ref")):
        return _result("defer", "absence_of_effect_not_evidenced", fid)
    if kind == "test_failed":
        return _result("correct", "functional_failure", fid,
                       ("verify_failure_evidence", "verify_remaining_budget_and_closeout",
                        "respect_rework_circuit"))
    if kind not in RECOVERABLE:
        return _result("defer", "unclassified_failure", fid)
    if observation.get("circuit_open") is not False:
        return _result("defer", "circuit_open_or_unknown", fid)
    retries = observation.get("retries_used")
    if type(retries) is not int or retries < 0:
        return _result("defer", "retry_history_unknown", fid)
    if retries >= 1:
        return _result("suspend", "retry_limit_reached", fid)
    if observation.get("cause_corrected") is not True:
        return _result("defer", "causal_repair_not_demonstrated", fid)
    if not _nonblank(observation.get("repair_ref")):
        return _result("defer", "repair_evidence_missing", fid)
    if observation["repair_ref"] == observation["proof_ref"]:
        return _result("defer", "repair_requires_distinct_evidence", fid)
    return _result("retry_candidate", "bounded_causal_recovery", fid, REQUIRED_CHECKS)
