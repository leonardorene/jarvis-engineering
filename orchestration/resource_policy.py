"""Strict offline resource and provisioning contracts (G-RM2/3).

Only an authorized controller adapter may produce observations or execute
provisioning. This module does not open database connections, launch shell
commands, or claim native containment.
"""
from datetime import datetime, timezone
import math
import re

from providers import _aware

KINDS = {"database", "redis", "worktree", "port", "fixture", "process_group"}
RESOURCE_FIELDS = {"id", "kind", "target", "owner", "generation"}


def _text(v):
    return isinstance(v, str) and bool(v) and v.strip() == v


def _id(v):
    return _text(v) and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", v) is not None


def _digest(v):
    return isinstance(v, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", v) is not None


def _bytes(v):
    return type(v) is int and 0 <= v <= 2**63 - 1


def _fresh(obs, now):
    start, until = _aware(obs.get("checked_at")), _aware(obs.get("valid_until"))
    return (start is not None and until is not None and start <= now < until
            and (now - start).total_seconds() <= 900
            and (until - start).total_seconds() <= 3600)


def _resource(row):
    if not isinstance(row, dict) or set(row) != RESOURCE_FIELDS:
        raise ValueError("invalid resource identity")
    if (not _id(row["id"]) or row["kind"] not in KINDS
            or not _text(row["target"]) or not _text(row["owner"])
            or type(row["generation"]) is not int or row["generation"] < 1):
        raise ValueError("invalid resource identity")
    return row


def _index(rows, validate, key):
    if not isinstance(rows, list):
        raise ValueError("expected resource observation list")
    out = {}
    for row in rows:
        row = validate(row)
        ident = row[key]
        if ident in out:
            raise ValueError("duplicate observation identity")
        out[ident] = row
    return out


def _named(row):
    if not isinstance(row, dict) or not _id(row.get("id")):
        raise ValueError("invalid named observation")
    return row


def assess(plan, observed, now=None):
    """Exact requirements; unknown or mismatched facts cannot pass."""
    now = datetime.now(timezone.utc) if now is None else now
    def out(reasons):
        return {"verdict": "PASS" if not reasons else "BLOCKED",
                "reasons": sorted(set(reasons)), "authorizes_execution": False,
                "proof_class": "offline"}
    try:
        if not isinstance(now, datetime) or now.tzinfo is None:
            raise ValueError("aware time required")
        if (not isinstance(plan, dict) or set(plan) != {"mission_digest", "resources", "dependencies", "volumes"}
                or not _digest(plan["mission_digest"])):
            raise ValueError("invalid resource plan")
        if (not isinstance(observed, dict) or observed.get("source") != "trusted_offline_fixture"
                or observed.get("mission_digest") != plan["mission_digest"] or not _fresh(observed, now)):
            return out(["resource_observation_unverified_or_stale"])
        required = _index(plan["resources"], _resource, "id")
        if not required or len({(r["kind"], r["target"]) for r in required.values()}) != len(required):
            raise ValueError("empty or aliased resource plan")
        seen = _index(observed.get("resources"), _named, "id")
        reasons = []
        if set(required) != set(seen):
            reasons.append("resource_allowlist_mismatch")
        for ident, expected in required.items():
            actual = seen.get(ident, {})
            if (any(actual.get(k) != expected[k] for k in RESOURCE_FIELDS)
                    or actual.get("exclusive_verified") is not True or actual.get("state") != "ready"):
                reasons.append("resource_not_owned_or_ready:" + ident)
        deps = plan["dependencies"]
        if not isinstance(deps, list) or not all(_id(d) for d in deps) or len(deps) != len(set(deps)):
            raise ValueError("invalid dependency list")
        dep_obs = _index(observed.get("dependencies"), _named, "id")
        if set(deps) != set(dep_obs):
            reasons.append("dependency_matrix_mismatch")
        for dep in deps:
            if dep_obs.get(dep, {}).get("status") != "PASS":
                reasons.append("dependency_not_ready:" + dep)
        volumes = _index(plan["volumes"], _named, "id")
        free = _index(observed.get("volumes"), _named, "id")
        if not volumes or set(volumes) != set(free):
            reasons.append("volume_matrix_mismatch")
        for name, volume in volumes.items():
            peak, floor = volume.get("peak_bytes"), volume.get("floor_bytes")
            if not _bytes(peak) or not _bytes(floor):
                raise ValueError("disk requirement invalid")
            sample = free.get(name, {}).get("free_bytes")
            if not _bytes(sample) or sample < peak + floor:
                reasons.append("disk_peak_or_floor_insufficient:" + name)
        auth = observed.get("auth", {})
        if (not isinstance(auth, dict) or auth.get("status") != "PASS"
                or auth.get("noninteractive") is not True or auth.get("read_only_probe") is not True):
            reasons.append("noninteractive_auth_unverified")
        containment = observed.get("containment", {})
        if (not isinstance(containment, dict) or containment.get("status") != "PASS"
                or containment.get("mandatory") is not True
                or containment.get("descendant_escape_blocked") is not True
                or containment.get("forbidden_destinations_blocked") is not True):
            reasons.append("mandatory_containment_unverified")
        return out(reasons)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return out(["resource_contract_invalid"])


def provision(resource, allowlist, adapter):
    """Ordered provisioning of a *new* disposable resource.

    Adapter is a trusted controller capability, not an agent command string.
    Each operation must report an affirmative result. No automatic adoption,
    rollback, deletion or mutation of an existing resource. A partial resource
    is quarantined for operator reconciliation.
    """
    stages = []
    def blocked(reason, partial=False):
        return {"status": "QUARANTINE" if partial else "BLOCKED",
                "reason": reason, "stages": stages, "authorized_for_use": False}
    try:
        resource = _resource(resource)
        approved = _index(allowlist, _resource, "id")
        if approved.get(resource["id"]) != resource:
            return blocked("resource_not_allowlisted")
        if adapter.exists(resource) is not False:
            return blocked("resource_exists_or_existence_unknown")
        stages.append("absence_verified")
        if adapter.create_exclusive(resource) is not True:
            return blocked("create_not_confirmed", partial=True)
        stages.append("created")
        if adapter.verify_created_identity(resource) is not True:
            return blocked("created_identity_unverified", partial=True)
        stages.append("created_identity_verified")
        if adapter.assign_owner(resource) is not True:
            return blocked("owner_assignment_failed", partial=True)
        stages.append("owner_assigned")
        if adapter.verify_owner(resource) is not True:
            return blocked("owner_unverified", partial=True)
        stages.append("owner_verified")
        if adapter.prepare(resource) is not True:
            return blocked("preparation_failed", partial=True)
        stages.append("prepared")
        if adapter.verify_owner(resource) is not True:
            return blocked("ownership_changed_after_preparation", partial=True)
        stages.append("ownership_reverified")
        return {"status": "READY", "stages": stages, "authorized_for_use": False,
                "reason": "controller_must_admit_use"}
    except Exception:
        return blocked("adapter_or_contract_error", partial="absence_verified" in stages)
