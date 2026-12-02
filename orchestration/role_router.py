"""Role-aware candidate selection; no live dispatch or authority.

The catalog is a controller-provided observation, not proof of native
authentication. Do not manufacture catalog facts from model names or from
the historical model-capabilities file. Revalidate and reserve under the
real authority before dispatch; a recommendation is not a reservation.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re

import budget_capacity
import providers
from continuity_journal import JournalError

POLICY = json.loads((Path(__file__).resolve().parent / "contracts" / "role-routing-policy.json").read_text())
REQUEST = {"role", "complexity", "risk", "required_capabilities", "budgets", "suspended"}
CATALOG = {"provider", "account_id", "harness", "model", "family", "tier", "reasoning",
           "capabilities", "origin", "source_ref", "checked_at", "valid_until"}


def _text(v):
    return isinstance(v, str) and bool(v) and v == v.strip()


def _unique_strings(v):
    return isinstance(v, list) and all(_text(x) for x in v) and len(v) == len(set(v))


def _out(reason, candidate=None, excluded=None, alternatives=None, profile=None):
    return {"decision": "candidate" if candidate else "defer", "reason": reason,
            "candidate": candidate, "excluded": excluded or [],
            "alternatives": alternatives or [], "routing_profile": profile,
            "policy_version": POLICY["version"],
            "authorizes_execution": False, "reservation_created": False,
            "native_identity_verified": False}


def _profile(request):
    advanced = (request["risk"] in POLICY["escalation_risks"]
                or request["complexity"] == "high")
    if request["role"] == "reviewer":
        return "reviewer_critical" if advanced else "reviewer_standard"
    if advanced:
        return "executor_advanced"
    if request["complexity"] == "low" and request["risk"] == "low":
        return "executor_economy"
    return "executor_standard"


def recommend(request, records, catalog, journal, now=None):
    """Read the anchored journal and rank eligible role candidates.

    Budget plans are provider-specific, never translated between providers.
    Capability and family facts are explicit catalog fields. All returned
    choices require independent identity/ownership/containment and admission.
    """
    now = datetime.now(timezone.utc) if now is None else now
    try:
        if (not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None
                or not isinstance(request, dict) or set(request) != REQUEST
                or type(request["suspended"]) is not bool
                or request["role"] not in ("root", "executor", "reviewer")
                or request["complexity"] not in providers.TIERS
                or request["risk"] not in ("low", "medium", "high", "critical")
                or not _unique_strings(request["required_capabilities"])
                or not request["required_capabilities"]
                or not isinstance(request["budgets"], dict)
                or not set(request["budgets"]) <= set(POLICY["allowed_harnesses"])):
            return _out("invalid_request")
        if request["suspended"]:
            return _out("mission_suspended")
        if request["role"] == "root":
            return _out("manual_root_pinned")
        if not isinstance(records, list) or not records or not isinstance(catalog, list):
            return _out("registry_or_catalog_missing")
        registry = {}
        for r in records:
            if not isinstance(r, dict) or providers.check_record(r):
                return _out("invalid_provider_record")
            p = providers.provider_identity(r["provider"])
            if p is None or p in registry:
                return _out("unknown_or_duplicate_provider")
            registry[p] = r
        holds = list(budget_capacity.active_holds(journal.read()).values())
        profile = _profile(request)
        role = POLICY["profiles"][profile]
        tier_min = max(providers.TIERS.index(role["minimum_tier"]),
                       providers.TIERS.index(request["complexity"]))
        effort_min = max(providers.LEVELS.index(role["minimum_reasoning"]),
                         providers.LEVELS.index(request["complexity"]))
        prefs = role["preferences"]
        options, excluded, seen = [], [], set()
        for row in catalog:
            if (not isinstance(row, dict) or set(row) != CATALOG
                    or not all(_text(row[k]) for k in ("provider", "account_id", "harness", "model", "family", "source_ref"))
                    or row["tier"] not in providers.TIERS or not _unique_strings(row["reasoning"])
                    or not set(row["reasoning"]) <= set(providers.LEVELS)
                    or not _unique_strings(row["capabilities"])):
                return _out("invalid_catalog_entry")
            p = providers.provider_identity(row["provider"])
            key = (p, row["account_id"], row["harness"], row["model"])
            if key in seen:
                return _out("duplicate_catalog_entry")
            seen.add(key)
            def skip(reason):
                excluded.append({"provider": p, "model": row["model"], "reason": reason})
            if p not in POLICY["allowed_harnesses"] or row["harness"] != POLICY["allowed_harnesses"][p]:
                skip("unsupported_native_harness")
                continue
            if (row["origin"] != "telemetry_fresh" or not providers._fresh_fact(row, now)):
                skip("catalog_not_fresh")
                continue
            checked, until = providers._aware(row["checked_at"]), providers._aware(row["valid_until"])
            if (now - checked).total_seconds() > providers.POLICY["observation_max_age_seconds"] or (
                    until - checked).total_seconds() > providers.POLICY["observation_max_validity_seconds"]:
                skip("catalog_not_fresh")
                continue
            record = registry.get(p)
            if record is None or record["auth"].get("account_id") != row["account_id"]:
                skip("account_not_bound")
                continue
            matches = [m for m in record["models"] if m["model"] == row["model"]]
            if (len(matches) != 1 or matches[0]["tier"] != row["tier"]
                    or set(matches[0]["reasoning"]) != set(row["reasoning"])):
                skip("catalog_registry_model_mismatch")
                continue
            model_key = [p, row["model"]]
            if model_key not in prefs:
                skip("model_not_in_reviewed_routing_profile")
                continue
            tier = providers.TIERS.index(row["tier"])
            levels = [l for l in providers.LEVELS[effort_min:] if l in row["reasoning"]]
            if tier < tier_min or not levels or not set(request["required_capabilities"]) <= set(row["capabilities"]):
                skip("insufficient_capabilities_tier_or_reasoning")
                continue
            if p not in request["budgets"]:
                skip("provider_specific_budget_missing")
                continue
            capacity = budget_capacity.evaluate(record, request["budgets"][p], holds, now)
            if capacity["decision"] != "capacity_candidate":
                skip(capacity["reason"])
                continue
            weekly = capacity["windows"]["weekly"]["used_pp"]
            economy = 2 if weekly >= 90 else 1 if weekly >= 80 else 0
            preference = prefs.index(model_key)
            choice = {"role": request["role"], "provider": p, "harness": row["harness"],
                      "account_id": row["account_id"], "model": row["model"], "reasoning": levels[0],
                      "tier": row["tier"], "catalog_source": row["source_ref"],
                      "capacity": capacity["windows"], "independent_agent_required": request["role"] == "reviewer"}
            options.append(((economy, preference, tier, providers.LEVELS.index(levels[0]), p, row["model"]), choice))
        if not options:
            return _out("no_eligible_role_candidate", excluded=excluded, profile=profile)
        ranked = [choice for _, choice in sorted(options, key=lambda x: x[0])]
        return _out("fresh_catalog_and_capacity_candidate", ranked[0], excluded,
                    alternatives=ranked[1:], profile=profile)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError, JournalError):
        return _out("invalid_or_unverifiable_input")
