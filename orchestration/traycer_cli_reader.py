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
from traycer_shadow import inspect_capture, NATIVE_EFFORTS

MAX_OUTPUT = 1024 * 1024
TIMEOUT = 20
HARNESSES = {"claude", "claude-code", "codex", "copilot"}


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
    """One-shot, three reads, no retries or live registry promotion."""
    out = {"status": "BLOCKED", "proof_class": "unattested_cli_shadow",
           "authorizes_execution": False, "dispatch_attempted": False,
           "reads": [], "observation": None,
           "policy_precedence": "owner_role_policy_over_advisory_global_guide"}
    try:
        if harness not in HARNESSES:
            raise ValueError("unsupported_harness")
        p = providers.provider_identity(harness)
        if p not in ("claude", "codex", "copilot"):
            raise ValueError("unsupported_provider")
        data = {}
        for q in ("models", "profiles", "limits"):
            data[q], meta = read(binary, q, harness, runner=runner, clock=clock)
            out["reads"].append(meta)
        row = {"provider": p, "harness": p, "checked_at": out["reads"][-1]["fetch_at"],
               "source_ref": "cli-shadow:" + out["reads"][-1]["stdout_sha256"],
               "models_text": _catalog(data["models"], p), "profiles": data["profiles"],
               "rate_limits": data["limits"]}
        observation = inspect_capture(row, clock())
        observation.pop("valid_until", None)
        observation["proof_class"] = "unattested_cli_shadow"
        observation["native_identity_verified"] = False
        out["observation"] = observation
        out["status"] = observation["status"]
        return out
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, subprocess.SubprocessError):
        out["reason"] = "cli_capture_unavailable_or_unverified"
        return out
