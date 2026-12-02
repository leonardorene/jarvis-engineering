"""Shadow reader of reported Traycer 1.5.4 MCP response fields.

No MCP connection is established here. Shapes are based on the operator's
inventory and must be checked against sanitized native captures. Never infer
account identity, capabilities, spend limit or provider authentication.
"""
from datetime import datetime, timedelta, timezone
import math
import re
import providers
from role_router import recommend
from traycer_adapter import normalize

MODEL_LINE = re.compile(r"([A-Za-z0-9._:/-]+)(?: \[(?:reasoningEffort: )?([A-Za-z|]+)\])?( \[fastMode\])?")
NATIVE_EFFORTS = {"claude": set(providers.LEVELS) | {"max"},
                  "codex": set(providers.LEVELS) | {"max", "ultra"},
                  "copilot": set(providers.LEVELS)}
FIELDS = {"provider", "harness", "checked_at", "source_ref", "models_text", "profiles", "rate_limits"}


def _ms(value):
    if type(value) is not int or value < 0:
        raise ValueError("epoch_milliseconds_required")
    try:
        return datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(milliseconds=value)
    except OverflowError:
        raise ValueError("epoch_milliseconds_out_of_range") from None


def _model_rows(text, provider):
    if not isinstance(text,str) or len(text)>65536:
        raise ValueError("invalid_model_catalog")
    out,seen=[],set()
    for line in text.splitlines():
        if not line.strip(): continue
        m=MODEL_LINE.fullmatch(line.strip())
        if m is None or m[1] in seen:
            raise ValueError("unknown_or_duplicate_model_line")
        seen.add(m[1])
        efforts=m[2].split("|") if m[2] else []
        if len(efforts)!=len(set(efforts)) or any(e not in NATIVE_EFFORTS[provider] for e in efforts):
            raise ValueError("unknown_reasoning_effort")
        out.append({"model":m[1],"reasoning":[e for e in efforts if e in providers.LEVELS],
                    "native_reasoning":efforts,"fast_mode_available":bool(m[3]),
                    "family":None,"tier":None,"capabilities":None})
    return out


def _window(row, expected_minutes, sample, now):
    if not isinstance(row,dict) or type(row.get("durationMinutes")) is not int or row["durationMinutes"]!=expected_minutes:
        raise ValueError("window_duration_not_verified")
    used=row.get("usedPercent")
    if type(used) not in (int,float) or not math.isfinite(used) or not 0<=used<=100:
        raise ValueError("invalid_native_percentage")
    reset=_ms(row.get("resetsAt"))
    if not now<reset or not 0<(reset-sample).total_seconds()<=expected_minutes*60:
        raise ValueError("stale_or_implausible_reset")
    return {"used_percent":used,"resets_at":reset.isoformat(),"unit":"percent_of_window",
            "duration_minutes":expected_minutes}


def inspect_capture(row, now=None):
    """Expose partial observations and gaps, not a canonical provider record."""
    now=datetime.now(timezone.utc) if now is None else now
    out={"status":"BLOCKED","provider":None,"account_id":None,"sampled_at":None,
         "windows":{},"models":[],"scoped_limits_present":None,"gaps":[],
         "authorizes_execution":False,"native_identity_verified":False,
         "additional_spend_verified":False,"proof_class":"shadow_import"}
    try:
        if not isinstance(now,datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("invalid_clock")
        if not isinstance(row,dict) or set(row)!=FIELDS:
            raise ValueError("invalid_capture_envelope")
        p=providers.provider_identity(row["provider"])
        out["provider"]=p
        if p not in ("claude","codex","copilot") or row["harness"]!=p:
            raise ValueError("provider_harness_mismatch")
        checked=providers._aware(row["checked_at"])
        if checked is None or not 0<=(now-checked).total_seconds()<providers.POLICY["observation_max_age_seconds"]:
            raise ValueError("fetch_time_missing_or_stale")
        if not isinstance(row["source_ref"],str) or not row["source_ref"].strip():
            raise ValueError("missing_source_reference")
        out["models"]=_model_rows(row["models_text"],p)
        profiles=row["profiles"]
        if not isinstance(profiles,dict) or providers.provider_identity(profiles.get("providerId"))!=p or not isinstance(profiles.get("profiles"),list):
            raise ValueError("profile_provider_mismatch")
        ambient=[x for x in profiles["profiles"] if isinstance(x,dict) and x.get("selection")=={"kind":"ambient"}]
        if len(ambient)!=1:
            raise ValueError("ambient_profile_ambiguous")
        if ambient[0].get("authStatus") not in (None, "authenticated"):
            raise ValueError("profile_authentication_unverified")
        out["gaps"].extend(["stable_provider_account_unavailable","reviewed_model_map_required",
                            "additional_spend_limit_unverified","native_collector_unattested"])
        if p=="copilot":
            out["gaps"].append("native_copilot_budget_unverified")
            return out
        raw=row["rate_limits"]
        if not isinstance(raw,dict) or not isinstance(raw.get("rateLimits"),dict):
            raise ValueError("rate_limits_missing")
        limits=raw["rateLimits"]
        if providers.provider_identity(limits.get("provider"))!=p or limits.get("available") is not True:
            raise ValueError("rate_limit_provider_or_availability_unverified")
        sample=_ms(raw.get("usageUpdatedAt"))
        if "usageUpdatedAt" in ambient[0] and _ms(ambient[0]["usageUpdatedAt"]) != sample:
            raise ValueError("profile_and_quota_sample_mismatch")
        if not sample<=checked or not 0<=(now-sample).total_seconds()<providers.POLICY["observation_max_age_seconds"]:
            raise ValueError("sample_missing_or_stale")
        out["sampled_at"]=sample.isoformat()
        out["sample_granularity"]="aggregate_provider_response"
        out["gaps"].append("per_window_sample_time_unavailable")
        # Preserve global observation time as such, never a per-window sample.
        if p=="claude":
            short,weekly=limits.get("fiveHour"),limits.get("sevenDay")
            scoped=any(limits.get(k) for k in ("sevenDayOpus","sevenDaySonnet","modelScoped"))
        else:
            short,weekly=limits.get("primary"),limits.get("secondary")
            scoped=any(limits.get(k) for k in ("extraWindows","individualLimit","rateLimitReachedType"))
        out["windows"]={"five_hour":_window(short,300,sample,now),
                        "weekly":_window(weekly,10080,sample,now)}
        out["scoped_limits_present"]=bool(scoped)
        if scoped: out["gaps"].append("additional_model_or_limit_constraints_unresolved")
        out["valid_until"]=min(sample+timedelta(seconds=providers.POLICY["observation_max_age_seconds"]),
                               checked+timedelta(seconds=providers.POLICY["observation_max_age_seconds"]),
                               *(providers._aware(w["resets_at"]) for w in out["windows"].values())).isoformat()
        out["status"]="SHADOW_PARTIAL"
        return out
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
        out["gaps"].append(str(exc) if isinstance(exc,ValueError) and re.fullmatch(r"[a-z_]+",str(exc)) else "invalid_capture")
        return out


def shadow_route(request, snapshot, model_map, evidence_root, journal, now=None):
    """Call the existing router on unprivileged normalized input unchanged."""
    observed=normalize(snapshot,model_map,evidence_root,now)
    decision=recommend(request,observed["records"],observed["catalog"],journal,now)
    # Defense in depth: an imported record cannot be promoted by this caller.
    return {"status":"SHADOW_ONLY","normalization":observed,
            "routing":{"decision":"defer","reason":decision["reason"],"candidate":None,
                       "authorizes_execution":False},
            "authorizes_execution":False,"dispatch_attempted":False}

def inspect_package(package):
    """Historical replay; the collection label is not an exact fetch timestamp."""
    result={"status":"BLOCKED","proof_class":"historical_capture_replay",
            "authorizes_execution":False,"dispatch_attempted":False,"providers":{}}
    try:
        if not isinstance(package,dict) or package.get("package")!="traycer-real-responses-sanitized" or package.get("traycer_cli")!="1.5.4":
            raise ValueError("unsupported_capture_package")
        reference=providers._aware(package.get("collected_at_local"))
        if reference is None or not isinstance(package.get("mcp"),dict):
            raise ValueError("invalid_capture_reference")
        mcp=package["mcp"]
        for p in ("claude","codex","copilot"):
            catalog=mcp.get("list_harness_models("+p+")")
            if catalog is None and p=="copilot":
                lines=[]
            elif isinstance(catalog,dict) and isinstance(catalog.get("lines"),list) and all(isinstance(v,str) and "\n" not in v and "\r" not in v for v in catalog["lines"]):
                lines=catalog["lines"]
            else:
                raise ValueError("invalid_packaged_model_catalog")
            row={"provider":p,"harness":p,"checked_at":reference.isoformat(),
                 "source_ref":"historical_capture_replay","models_text":"\n".join(lines),
                 "profiles":mcp["list_provider_profiles("+p+")"],
                 "rate_limits":mcp["get_provider_profile_rate_limits("+p+", ambient)"]}
            observation=inspect_capture(row,reference)
            observation.pop("valid_until",None)
            observation["proof_class"]="historical_capture_replay"
            observation["live_freshness_verified"]=False
            observation["exact_fetch_time_verified"]=False
            if catalog is None: observation["gaps"].append("model_catalog_not_captured")
            result["providers"][p]=observation
        result["reference_time"]=reference.isoformat()
        result["status"]="REPLAY_PARTIAL" if any(v["status"]=="SHADOW_PARTIAL" for v in result["providers"].values()) else "BLOCKED"
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        result["status"]="BLOCKED"
        result["reason"]="invalid_or_unsupported_package"
    return result
