"""Read-only Traycer capture normalization, not a native collector.

Input is a deliberately versioned INTERCHANGE contract, not a claim about
Traycer's current API response. A reviewed local collector must supply it.
All imports remain operator-observed and auto_enabled=False: file contents,
source labels and hashes do not authenticate an account or authorize dispatch.
"""
from datetime import datetime, timedelta, timezone
import math
import re

import providers
from continuity_authority import digest, verify_manifest

WINDOWS = {"five_hour", "weekly"}
HARNESS = {"claude": "claude", "codex": "codex"}
SHA = re.compile(r"sha256:[a-f0-9]{64}")
MODEL = {"provider", "harness", "model", "family", "tier", "capabilities",
         "source_ref", "review_manifest"}
CAPTURE = {"provider", "harness", "source_ref", "checked_at", "sampled_at",
           "account", "auth_state", "availability_state", "windows", "models", "spend"}


def _text(v):
    return isinstance(v, str) and bool(v) and v.strip() == v


def _strings(v):
    return isinstance(v, list) and bool(v) and all(_text(x) for x in v) and len(v) == len(set(v))


def _time(v):
    t = providers._aware(v)
    if t is None:
        raise ValueError("timestamp_missing_or_invalid")
    return t


def _iso(t):
    return t.astimezone(timezone.utc).isoformat()


def _fresh(t, now):
    return 0 <= (now - t).total_seconds() < providers.POLICY["observation_max_age_seconds"]


def _percent(v):
    return type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 100


def _mapping(registry, root):
    if not isinstance(registry, dict) or set(registry) != {"version", "entries"} or registry["version"] != "1.0" or not isinstance(registry["entries"], list):
        raise ValueError("invalid_model_map")
    out = {}
    for row in registry["entries"]:
        if (not isinstance(row, dict) or set(row) != MODEL
                or not all(_text(row[k]) for k in ("provider", "harness", "model", "family", "source_ref"))
                or row["provider"] not in HARNESS or HARNESS[row["provider"]] != row["harness"]
                or row["tier"] not in providers.TIERS or not _strings(row["capabilities"])):
            raise ValueError("invalid_model_map_entry")
        key = (row["provider"], row["harness"], row["model"])
        if key in out:
            raise ValueError("duplicate_model_map_entry")
        verify_manifest(root, row["review_manifest"])
        out[key] = row
    return out


def _normalize(row, mapping, now):
    if not isinstance(row, dict) or set(row) != CAPTURE:
        raise ValueError("invalid_capture_shape")
    p = providers.provider_identity(row["provider"])
    if p not in HARNESS or row["harness"] != HARNESS[p]:
        raise ValueError("unsupported_provider_or_harness")
    if not _text(row["source_ref"]):
        raise ValueError("missing_capture_source")
    checked, sampled = _time(row["checked_at"]), _time(row["sampled_at"])
    if sampled > checked or not _fresh(sampled, now) or not _fresh(checked, now):
        raise ValueError("stale_or_inconsistent_sample")
    account = row["account"]
    if (not isinstance(account, dict) or set(account) != {"id", "kind", "source_ref", "checked_at"}
            or account["kind"] != "provider_account" or not isinstance(account["id"], str)
            or not SHA.fullmatch(account["id"]) or not _text(account["source_ref"])):
        raise ValueError("stable_account_identity_unavailable")
    account_at = _time(account["checked_at"])
    if not _fresh(account_at, now) or account_at > checked:
        raise ValueError("account_observation_stale")
    if row["auth_state"] != "authenticated" or row["availability_state"] != "usable":
        raise ValueError("authentication_or_availability_unverified")
    windows, resets = {}, []
    if not isinstance(row["windows"], list):
        raise ValueError("invalid_windows")
    for w in row["windows"]:
        if (not isinstance(w, dict) or set(w) != {"kind", "unit", "usedPercent", "resetsAt"}
                or w["kind"] not in WINDOWS or w["kind"] in windows
                or w["unit"] != "percent_of_window" or not _percent(w["usedPercent"])):
            raise ValueError("invalid_or_duplicate_native_window")
        reset = _time(w["resetsAt"])
        if not now < reset or not 0 < (reset - sampled).total_seconds() <= providers.POLICY["window_max_span_seconds"][w["kind"]]:
            raise ValueError("expired_or_implausible_reset")
        windows[w["kind"]] = {"kind": w["kind"], "unit": w["unit"],
                              "used_percent": w["usedPercent"], "resets_at": _iso(reset)}
        resets.append(reset)
    if set(windows) != WINDOWS:
        raise ValueError("both_native_windows_required")
    spend = row["spend"]
    if (not isinstance(spend, dict) or set(spend) != {"account_id", "state", "limit", "evidence", "source_ref", "checked_at"}
            or spend["account_id"] != account["id"] or spend["state"] != "disabled"
            or type(spend["limit"]) not in (int, float) or spend["limit"] != 0
            or spend["evidence"] != "spend_limit_zero" or not _text(spend["source_ref"])):
        raise ValueError("zero_additional_spend_not_evidenced")
    spend_at = _time(spend["checked_at"])
    if not _fresh(spend_at, now) or spend_at > checked:
        raise ValueError("spend_observation_stale")
    expiry = min(*resets, *(t + timedelta(seconds=providers.POLICY["observation_max_age_seconds"])
                            for t in (sampled, checked, account_at, spend_at)))
    if expiry <= now:
        raise ValueError("observation_expired")
    source = row["source_ref"]
    def observed(src=source, when=checked):
        return {"origin": "operator_observed", "source_ref": src,
                "checked_at": _iso(when), "valid_until": _iso(expiry)}
    models, catalog, missing, seen = [], [], [], set()
    if not isinstance(row["models"], list):
        raise ValueError("invalid_observed_models")
    for m in row["models"]:
        if (not isinstance(m, dict) or set(m) != {"model", "reasoning"}
                or not _text(m["model"]) or m["model"] in seen or not _strings(m["reasoning"])
                or not set(m["reasoning"]) <= set(providers.LEVELS)):
            raise ValueError("invalid_or_duplicate_observed_model")
        seen.add(m["model"])
        known = mapping.get((p, row["harness"], m["model"]))
        if known is None:
            missing.append(m["model"])
            continue
        model = {"model": m["model"], "reasoning": m["reasoning"], "tier": known["tier"]}
        models.append(model)
        catalog.append({**model, "provider": p, "harness": row["harness"],
                        "account_id": account["id"], "family": known["family"],
                        "capabilities": known["capabilities"],
                        **observed("capture:" + digest({"source": source, "map": known}))})
    if not models:
        raise ValueError("no_reviewed_exact_model_mapping")
    auth = observed(account["source_ref"], account_at)
    del auth["valid_until"]
    quota = observed()
    quota.update(state="exhausted" if windows["five_hour"]["used_percent"] >= 100 else "usable",
                 used_percent=windows["five_hour"]["used_percent"], sampled_at=_iso(sampled))
    record = {"contract_version": "1.0", "provider": p,
              "auth": {**auth, "state": "authenticated", "account_id": account["id"]},
              "availability": {**observed(), "state": "usable"}, "quota": quota,
              "routing": {"auto_enabled": False, "reason": "shadow_capture_not_native_attestation"},
              "models": models, "budget": {**observed(), "sampled_at": _iso(sampled),
                 "account_id": account["id"], "windows": [windows[k] for k in ("five_hour", "weekly")],
                 "additional_spend": {**observed(spend["source_ref"], spend_at),
                                      "state": "disabled", "evidence": "spend_limit_zero", "account_id": account["id"]}}}
    if providers.check_record(record):
        raise ValueError("canonical_provider_contract_rejected")
    return record, catalog, missing


def normalize(snapshot, model_map, evidence_root, now=None):
    """Normalize imported observations, preserving gaps and never enabling auto routing."""
    out = {"status": "BLOCKED", "records": [], "catalog": [], "diagnostics": [],
           "authorizes_execution": False, "native_identity_verified": False,
           "writes_live_registry": False, "proof_class": "shadow_import"}
    now = datetime.now(timezone.utc) if now is None else now
    try:
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("invalid_clock")
        if (not isinstance(snapshot, dict) or set(snapshot) != {"version", "providers"}
                or snapshot["version"] != "1.0" or not isinstance(snapshot["providers"], list)):
            raise ValueError("invalid_capture_envelope")
        mapping = _mapping(model_map, evidence_root)
        identities = [providers.provider_identity(r.get("provider")) for r in snapshot["providers"] if isinstance(r, dict)]
        if len(identities) != len(snapshot["providers"]) or len(set(identities)) != len(identities):
            raise ValueError("duplicate_or_malformed_provider_capture")
        for p, row in zip(identities, snapshot["providers"]):
            try:
                record, catalog, missing = _normalize(row, mapping, now)
                out["records"].append(record)
                out["catalog"].extend(catalog)
                if missing:
                    out["diagnostics"].append({"provider": p, "reason": "unmapped_models_excluded", "count": len(missing)})
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
                # No raw account identifiers, tokens, or unexpected input values in diagnostics.
                out["diagnostics"].append({"provider": p, "reason": str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)) else "invalid_provider_capture"})
        if out["records"]:
            out["status"] = "SHADOW_PARTIAL" if out["diagnostics"] else "SHADOW_READY"
        return out
    except (ValueError, OSError, TypeError, KeyError, AttributeError, OverflowError):
        out["diagnostics"].append({"reason": "invalid_capture_or_unverified_model_map"})
        return out
