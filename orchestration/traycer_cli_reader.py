"""Allowlisted deterministic Traycer CLI reader, shadow only.

The operator must supply the trusted installed executable. No MCP, shell,
monitor, dispatch, registry writes, hooks, or automatic repeated polling.
CLI response shapes are based on the Mac operator report; native validation
is required. Digests record received bytes, not authenticated provenance.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess

import providers
from traycer_shadow import inspect_capture, NATIVE_EFFORTS, _ms

MAX_OUTPUT = 1024 * 1024
TIMEOUT = 20
HARNESSES = {"claude", "codex", "copilot"}


def _now():
    return datetime.now(timezone.utc)


def _argv(binary, query, harness):
    if not isinstance(binary, str) or not Path(binary).is_absolute() or Path(binary).name != "traycer":
        raise ValueError("absolute_trusted_traycer_path_required")
    if harness not in HARNESSES:
        raise ValueError("unsupported_harness")
    commands = {"models": ["agent", "list-harness-models", harness],
                "profiles": ["agent", "list-profiles", harness],
                "limits": ["agent", "profile-rate-limits", harness, "--profile", "ambient"]}
    if query not in commands:
        raise ValueError("query_not_allowlisted")
    return [binary, *commands[query], "--json"]


def read(binary, query, harness, *, runner=subprocess.run, clock=_now):
    """One read. No retries. Return parsed data internally and metadata.
    
    stdout/stderr captured by subprocess; max output checked after exit,
    not a hard resource sandbox. Raw bytes never emitted by collector.
    """
    argv = _argv(binary, query, harness)
    before = clock()
    proc = runner(argv, capture_output=True, timeout=TIMEOUT, check=False, shell=False)
    after = clock()
    raw = proc.stdout
    if not isinstance(raw, bytes) or len(raw) > MAX_OUTPUT:
        raise ValueError("invalid_or_oversized_cli_output")
    if proc.returncode != 0:
        raise ValueError("cli_read_failed")
    # Only a single successful result is accepted. Unknown NDJSON event
    # kinds are not assumed harmless; review real CLI shapes first.
    lines = [line for line in raw.splitlines() if line.strip()]
    if len(lines) != 1:
        raise ValueError("unexpected_ndjson_envelope")
    envelope = json.loads(lines[0])
    if (not isinstance(envelope, dict) or envelope.get("type") != "result"
            or envelope.get("status") != "ok" or "data" not in envelope or "error" in envelope):
        raise ValueError("cli_result_not_ok")
    fetched = providers._aware(envelope.get("timestamp"))
    if fetched is None or not before <= fetched <= after:
        raise ValueError("cli_fetch_timestamp_unverified")
    return envelope["data"], {"argv": argv, "stdout_sha256": hashlib.sha256(raw).hexdigest(),
                              "fetch_at": fetched.isoformat(), "started_at": before.isoformat(),
                              "ended_at": after.isoformat()}


def _catalog(data, provider):
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        raise ValueError("invalid_structured_model_catalog")
    lines = []
    for m in data["models"]:
        if (not isinstance(m, dict) or not isinstance(m.get("id"), str)
                or not re.fullmatch(r"[A-Za-z0-9._:/-]+", m["id"])
                or not isinstance(m.get("reasoningEfforts"), list)
                or not all(isinstance(e, str) and e in NATIVE_EFFORTS[provider] for e in m["reasoningEfforts"])
                or type(m.get("fastModeAvailable")) is not bool):
            raise ValueError("unrecognized_structured_model")
        efforts = m["reasoningEfforts"]
        lines.append(m["id"] + (" [" + "|".join(efforts) + "]" if efforts else "")
                     + (" [fastMode]" if m["fastModeAvailable"] else ""))
    return "\n".join(lines)


def collect(binary, harness, *, runner=subprocess.run, clock=_now):
    """One-shot, at most four reads; one bounded profile-cache reconciliation."""
    out = {"status": "BLOCKED", "proof_class": "unattested_cli_shadow",
           "authorizes_execution": False, "dispatch_attempted": False,
           "reads": [], "observation": None, "profile_rereads": 0,
           "policy_precedence": "owner_role_policy_over_advisory_global_guide"}
    try:
        if harness not in HARNESSES:
            raise ValueError("unsupported_harness")
        p = providers.provider_identity(harness)
        if p not in ("claude", "codex", "copilot"):
            raise ValueError("unsupported_provider")
        data = {}
        metadata = {}
        def query(q):
            data[q], meta = read(binary, q, harness, runner=runner, clock=clock)
            metadata[q] = meta
            out["reads"].append(meta)
        query("models")
        models = _catalog(data["models"], p)
        query("limits")
        query("profiles")
        def inspect():
            # Bind quota sample to its ORIGINAL fetch, never to the later
            # profile reread. All invocation receipts remain in reads.
            limits_meta = metadata["limits"]
            row = {"provider": p, "harness": p, "checked_at": limits_meta["fetch_at"],
                   "source_ref": "cli-shadow:" + limits_meta["stdout_sha256"],
                   "models_text": models, "profiles": data["profiles"],
                   "rate_limits": data["limits"]}
            observation = inspect_capture(row, clock())
            if p != "copilot":
                profiles = data["profiles"]
                ambient = [x for x in profiles.get("profiles", []) if isinstance(x, dict)
                           and x.get("selection") == {"kind": "ambient"}]
                if len(ambient) == 1:
                    # Missing timestamps never count as a match.
                    if "usageUpdatedAt" not in ambient[0]:
                        observation.update(status="BLOCKED", windows={})
                        observation["gaps"].append("profile_sample_missing")
                    else:
                        profile_sample = _ms(ambient[0]["usageUpdatedAt"])
                        profile_fetch = providers._aware(metadata["profiles"]["fetch_at"])
                        if profile_sample > profile_fetch:
                            observation.update(status="BLOCKED", windows={})
                            observation["gaps"].append("profile_sample_postdates_fetch")
            return observation
        observation = inspect()
        # Only a structurally valid, older profile cache can trigger this
        # single reread. A newer sample cannot be reconciled with old quota
        # by rereading profiles; other failures are not retried.
        if (p != "copilot" and observation["status"] == "BLOCKED"
                and "profile_and_quota_sample_mismatch" in observation["gaps"]
                and "profile_sample_postdates_fetch" not in observation["gaps"]):
            profiles = data["profiles"]["profiles"]
            ambient = [x for x in profiles if isinstance(x, dict)
                       and x.get("selection") == {"kind": "ambient"}]
            quota_sample = _ms(data["limits"]["usageUpdatedAt"])
            quota_fetch = providers._aware(metadata["limits"]["fetch_at"])
            profile_sample = _ms(ambient[0]["usageUpdatedAt"])
            now = clock()
            if (profile_sample < quota_sample <= quota_fetch <= now
                    and (now - quota_sample).total_seconds() < providers.POLICY["observation_max_age_seconds"]):
                out["profile_rereads"] = 1
                query("profiles")
                observation = inspect()
        observation.pop("valid_until", None)
        observation["proof_class"] = "unattested_cli_shadow"
        observation["native_identity_verified"] = False
        out["observation"] = observation
        out["status"] = observation["status"]
        return out
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, subprocess.SubprocessError):
        out["reason"] = "cli_capture_unavailable_or_unverified"
        return out
