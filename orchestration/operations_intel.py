"""Append-only incident and usage evidence on the v2 journal.

Historical reports, synthetic evidence and native observations are distinct.
No telemetry collector, price inference, policy auto-change or native grant.
Only trusted controller adapters may attest observations.
"""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re

from continuity_authority import digest, verify_manifest
from continuity_journal import JournalError
from providers import _aware, provider_identity

INCIDENT = "learning.incident"
RESOLUTION = "learning.resolution"
USAGE = "efficiency.turn"
QUOTA = "efficiency.quota_sample"
PHASES = {"planning", "implementation", "coordination", "review", "validation", "rework", "closing", "unknown"}
CLASSES = {"historical_report", "offline_fixture", "native_observed"}
TOKEN_FIELDS = ("uncached_input", "cached_input", "cache_write", "output")
FIELDS = {"provider", "account_id", "turn_id", "agent_id", "model", "mission_id", "claim_id",
          "phase", "proof_class", "source_ref", "observed_at", "tokens", "elapsed_seconds",
          "api_equivalent_usd", "actual_usd"}
HEX = re.compile(r"[a-f0-9]{64}")


def _text(v):
    return isinstance(v, str) and bool(v.strip()) and v == v.strip()


def _sha(v):
    return isinstance(v, str) and HEX.fullmatch(v) is not None


def _count(v):
    return v is None or (type(v) is int and 0 <= v <= 2**63 - 1)


def _money(v):
    if v is None:
        return None
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,8})?", v):
        raise ValueError("money must be a decimal string or null")
    return Decimal(v)


def _time(value):
    d = _aware(value)
    if d is None:
        raise ValueError("timezone-aware timestamp required")
    return d


def _record(journal, eid, kind, payload):
    def decide(events):
        old = next((e for e in events if e["event_id"] == eid), None)
        if old:
            if old["kind"] != kind or digest(old["payload"]) != digest(payload):
                raise JournalError("evidence identity reused with different content")
            return {"status": "duplicate", "id": eid}, None
        return {"status": "recorded", "id": eid}, (eid, kind, payload)
    return journal.transact(decide)


def record_incident(journal, item, evidence_root):
    required = {"scope", "category", "fingerprint", "occurrence_ref", "proof_class",
                "observed_at", "impact", "manifest"}
    if not isinstance(item, dict) or set(item) != required:
        raise ValueError("invalid incident record")
    for key in ("scope", "category", "fingerprint", "occurrence_ref"):
        if not _text(item[key]):
            raise ValueError("incident identity incomplete")
    if item["proof_class"] not in CLASSES or item["impact"] not in ("unknown", "confirmed", "none_proven"):
        raise ValueError("invalid incident classification")
    _time(item["observed_at"])
    verify_manifest(evidence_root, item["manifest"])
    group = digest({key: item[key] for key in ("scope", "category", "fingerprint")})
    eid = "incident:" + digest({"group": group, "occurrence_ref": item["occurrence_ref"]})
    return _record(journal, eid, INCIDENT, {**item, "group": group})


def resolve_incident(journal, occurrence_id, proof, evidence_root):
    """Mitigation is not resolution. An independent evidence source must prove it."""
    required = {"status", "reviewer", "executor", "checked_at", "revision", "manifest",
                "control", "contraproof", "impact_reconciled", "proof_class"}
    if not isinstance(proof, dict) or set(proof) != required:
        raise ValueError("invalid resolution evidence")
    if (proof["status"] not in ("mitigated", "resolved") or proof["proof_class"] not in CLASSES
            or not _text(proof["reviewer"]) or not _text(proof["executor"])
            or proof["reviewer"] == proof["executor"] or not isinstance(proof["revision"], str)
            or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", proof["revision"])):
        raise ValueError("invalid resolution binding")
    checked = _time(proof["checked_at"])
    verify_manifest(evidence_root, proof["manifest"])
    if proof["status"] == "resolved" and (proof["control"] != "PASS"
            or proof["contraproof"] != "FAIL_EXPECTED" or proof["impact_reconciled"] is not True):
        raise ValueError("resolution requires control, contraproof and impact reconciliation")

    def decide(events):
        incident = next((e for e in events if e["event_id"] == occurrence_id and e["kind"] == INCIDENT), None)
        if incident is None or checked <= _time(incident["payload"]["observed_at"]):
            raise JournalError("resolution must reference an earlier occurrence")
        original = incident["payload"]
        if original["proof_class"] == "native_observed" and proof["status"] == "resolved" and proof["proof_class"] != "native_observed":
            raise JournalError("offline proof cannot resolve a native incident")
        if not set(proof["manifest"].values()).isdisjoint(original["manifest"].values()):
            raise JournalError("resolution needs new evidence")
        prior = [e["payload"] for e in events if e["kind"] == RESOLUTION and e["payload"]["occurrence_id"] == occurrence_id]
        if prior and _time(prior[-1]["checked_at"]) >= checked:
            raise JournalError("resolution evidence is stale")
        if prior and prior[-1]["status"] == "resolved":
            raise JournalError("historical resolution is immutable; record a recurrence")
        eid = "resolution:" + digest({"occurrence": occurrence_id, "proof": proof})
        return {"status": proof["status"], "id": eid}, (eid, RESOLUTION, {**proof, "occurrence_id": occurrence_id})

    return journal.transact(decide)


def incident_report(events):
    groups = defaultdict(list)
    resolutions = {}
    for event in events:
        p = event["payload"]
        if event["kind"] == INCIDENT:
            groups[p["group"]].append({"id": event["event_id"], **p})
        elif event["kind"] == RESOLUTION:
            resolutions[p["occurrence_id"]] = p
    report = []
    for gid, occurrences in sorted(groups.items()):
        # Preserve historical reports as separate from observed recurrence counts.
        occurrences.sort(key=lambda r: (_time(r["observed_at"]), r["id"]))
        statuses = []
        for row in occurrences:
            resolution = resolutions.get(row["id"])
            statuses.append({**row, "status": resolution["status"] if resolution else "open",
                             "resolution": resolution})
        report.append({"group": gid, "scope": occurrences[0]["scope"], "category": occurrences[0]["category"],
                       "occurrences": statuses, "observed_native": sum(r["proof_class"] == "native_observed" for r in statuses),
                       "historical_reports": sum(r["proof_class"] == "historical_report" for r in statuses),
                       "unresolved": sum(r["status"] != "resolved" for r in statuses),
                       "auto_apply_policy": False})
    return report


def record_turn(journal, row):
    if not isinstance(row, dict) or set(row) != FIELDS:
        raise ValueError("invalid turn evidence shape")
    provider = provider_identity(row["provider"])
    if provider is None or row["proof_class"] not in CLASSES or row["phase"] not in PHASES:
        raise ValueError("unknown provider, phase or proof class")
    if not all(_text(row[k]) for k in ("account_id", "turn_id", "agent_id", "model", "mission_id", "source_ref")):
        raise ValueError("turn identity incomplete")
    if row["claim_id"] is not None and not _sha(row["claim_id"]):
        raise ValueError("invalid claim identity")
    _time(row["observed_at"])
    tokens = row["tokens"]
    if (not isinstance(tokens, dict) or set(tokens) != set(TOKEN_FIELDS) | {"reasoning_subset"}
            or not all(_count(v) for v in tokens.values()) or not _count(row["elapsed_seconds"])):
        raise ValueError("invalid token/time observation")
    if (tokens["reasoning_subset"] is not None and tokens["output"] is not None
            and tokens["reasoning_subset"] > tokens["output"]):
        raise ValueError("reasoning is a subset of inclusive output, not extra tokens")
    _money(row["api_equivalent_usd"])
    _money(row["actual_usd"])
    # Identity is provider-native turn ID scoped to the account, not the agent's label.
    eid = "turn:" + digest({"provider": provider, "account_id": row["account_id"], "turn_id": row["turn_id"]})
    return _record(journal, eid, USAGE, {**row, "provider": provider})


def record_quota(journal, row):
    fields = {"provider", "account_id", "window", "resets_at", "sampled_at",
              "used_percent", "source_ref", "proof_class"}
    if not isinstance(row, dict) or set(row) != fields:
        raise ValueError("invalid aggregate quota sample")
    provider = provider_identity(row["provider"])
    if (provider not in ("codex", "claude") or row["window"] not in ("five_hour", "weekly")
            or row["proof_class"] not in CLASSES or not _text(row["source_ref"]) or not _text(row["account_id"])
            or type(row["used_percent"]) not in (int, float) or not 0 <= row["used_percent"] <= 100):
        raise ValueError("invalid native percent sample")
    sampled, reset = _time(row["sampled_at"]), _time(row["resets_at"])
    if sampled >= reset:
        raise ValueError("sample is outside its window")
    payload = {**row, "provider": provider, "sampled_at": sampled.astimezone(timezone.utc).isoformat(),
               "resets_at": reset.astimezone(timezone.utc).isoformat(), "attribution": "shared_account_only"}
    eid = "quota:" + digest({key: payload[key] for key in ("provider", "account_id", "window", "sampled_at", "resets_at")})
    return _record(journal, eid, QUOTA, payload)


def usage_report(events, *, proof_class, start, end):
    """Half-open time window; report missingness and all work, not just successful turns.

    EC synthetic acceptance lacks real timestamps/coverage guarantees. Therefore
    this report never manufactures tokens-per-accepted from unrelated turns.
    """
    begin, finish = _time(start), _time(end)
    if begin >= finish or proof_class not in CLASSES:
        raise ValueError("invalid report scope")
    rows = [e["payload"] for e in events if e["kind"] == USAGE and e["payload"]["proof_class"] == proof_class
            and begin <= _time(e["payload"]["observed_at"]) < finish]
    groups = defaultdict(list)
    for row in rows:
        groups[(row["provider"], row["phase"])].append(row)
    out = []
    for (provider, phase), subset in sorted(groups.items()):
        known = {k: [r["tokens"][k] for r in subset if r["tokens"][k] is not None] for k in TOKEN_FIELDS}
        complete = [r for r in subset if all(r["tokens"][k] is not None for k in TOKEN_FIELDS)]
        money = {}
        for key in ("api_equivalent_usd", "actual_usd"):
            values = [_money(r[key]) for r in subset if r[key] is not None]
            money[key] = {"observed_sum": str(sum(values)) if values else None, "measured": len(values)}
        out.append({"provider": provider, "phase": phase, "turns": len(subset), "complete_token_turns": len(complete),
                    "known_tokens": {k: {"sum": sum(v) if v else None, "measured": len(v)} for k, v in known.items()},
                    "processed_tokens_complete_turns": sum(sum(r["tokens"][k] for k in TOKEN_FIELDS) for r in complete) if complete else None,
                    "money": money})
    samples = [e["payload"] for e in events if e["kind"] == QUOTA and e["payload"]["proof_class"] == proof_class
               and begin <= _time(e["payload"]["sampled_at"]) < finish]
    return {"proof_class": proof_class, "start": start, "end": end, "groups": out,
            "turns": len(rows), "shared_quota_samples": samples, "tokens_per_accepted": None,
            "acceptance_denominator_status": "not_verified", "auto_apply_policy": False}
