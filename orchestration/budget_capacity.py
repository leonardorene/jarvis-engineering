"""Logical percent-window capacity holds for the v2 journal, not dispatch authority.

The legacy routing contract remains intact. A hold protects capacity between
cooperative reservation consumers in one journal. Native source/account
attestation, release/reconciliation and EC01 start authorization are separate
gates. Holds do not expire on a reset and never imply permission to spend.
"""
from datetime import datetime, timezone
from decimal import Decimal
import math
import re

import providers
from efficiency import DEFAULT_JUMP_MARGIN
from continuity_journal import JournalError

WINDOWS = ("five_hour", "weekly")
FIELDS = {"work_pp", "latency_pp", "closeout_pp"}
EVENT = "budget.reservation.created"
HOLD_FIELDS = {"mission_digest", "provider", "account_id", "windows", "plan",
               "sampled_at", "source_ref"}


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _pp(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError("invalid percentage-point value")
    return Decimal(str(value))


def _plan(request):
    if not isinstance(request, dict) or set(request) != set(WINDOWS):
        raise ValueError("separate complete plans for both windows required")
    out = {}
    for kind in WINDOWS:
        row = request[kind]
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError("work, latency and closeout required for each window")
        amounts = {key: _pp(value) for key, value in row.items()}
        if (amounts["work_pp"] <= 0 or amounts["closeout_pp"] <= 0
                or amounts["latency_pp"] < Decimal(str(DEFAULT_JUMP_MARGIN))):
            raise ValueError("work/closeout and minimum latency margin required")
        if sum(amounts.values()) > 100:
            raise ValueError("window plan exceeds 100 percentage points")
        out[kind] = amounts
    return out


def _iso(value):
    parsed = providers._aware(value)
    if parsed is None:
        raise ValueError("window reset identity unknown")
    return parsed.astimezone(timezone.utc).isoformat()


def _out(decision, reason, **extra):
    return {"decision": decision, "reason": reason, "authorizes_execution": False, **extra}


def _fresh(record, now):
    checked = providers._aware(record.get("checked_at"))
    if (record.get("origin") != "telemetry_fresh" or not _text(record.get("source_ref"))
            or checked is None or checked > now
            or (now - checked).total_seconds() > providers.POLICY["observation_max_age_seconds"]):
        return False
    if "valid_until" in record:
        until = providers._aware(record["valid_until"])
        if until is None or not checked < until or now >= until:
            return False
    return True


def evaluate(record, request, holds=(), now=None):
    """Assess headroom independently per window. No authority is returned."""
    now = datetime.now(timezone.utc) if now is None else now
    try:
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("timezone-aware observation time required")
        if not isinstance(record, dict) or providers.check_record(record):
            raise ValueError("provider record invalid")
        provider = providers.provider_identity(record["provider"])
        if provider not in ("codex", "claude") or providers.POLICY["native_units"].get(provider) != "percent_of_window":
            raise ValueError("native percent provider not verified")
        budget = record.get("budget")
        if not isinstance(budget, dict):
            raise ValueError("both native windows required; legacy quota is insufficient")
        account = budget["account_id"]
        if not _text(account) or account != record["auth"].get("account_id"):
            raise ValueError("account identity not bound to authentication")
        for item in (record["auth"], record["availability"], record["quota"], budget, budget["additional_spend"]):
            if not _fresh(item, now):
                raise ValueError("provider observation not fresh")
        for item in (record["quota"], budget):
            if "sampled_at" not in item or providers.sample_problems(item, now):
                raise ValueError("actual sample time missing or stale")
        amounts = _plan(request)
        by_kind = {row["kind"]: row for row in budget["windows"]}
        if set(by_kind) != set(WINDOWS) or any(row["unit"] != "percent_of_window" for row in by_kind.values()):
            raise ValueError("both independent native percentage windows required")
        resets = {kind: _iso(by_kind[kind]["resets_at"]) for kind in WINDOWS}
        used = {kind: _pp(by_kind[kind]["used_percent"]) for kind in WINDOWS}
        used["five_hour"] = max(used["five_hour"], _pp(record["quota"]["used_percent"]))
        pending = {kind: Decimal(0) for kind in WINDOWS}
        for hold in holds:
            if not isinstance(hold, dict) or set(hold) != HOLD_FIELDS:
                raise ValueError("reservation history malformed")
            if (hold["provider"] not in ("codex", "claude") or not _text(hold["account_id"])
                    or not isinstance(hold["mission_digest"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", hold["mission_digest"])
                    or not _text(hold["source_ref"]) or providers._aware(hold["sampled_at"]) is None):
                raise ValueError("reservation identity malformed")
            previous = _plan(hold["plan"])
            if not isinstance(hold["windows"], dict) or set(hold["windows"]) != set(WINDOWS):
                raise ValueError("reservation window identity malformed")
            previous_resets = {kind: _iso(hold["windows"][kind]) for kind in WINDOWS}
            if (hold["provider"], hold["account_id"]) != (provider, account):
                continue
            if previous_resets != resets:
                return _out("defer", "unreconciled_reservation_across_reset")
            for kind in WINDOWS:
                pending[kind] += sum(previous[kind].values())
        weekly = amounts["weekly"]
        weekly_plan = {"increment_percent": float(weekly["work_pp"]),
                       "latency_margin_percent": float(weekly["latency_pp"]),
                       "closing_percent": float(weekly["closeout_pp"]),
                       "mission_reserve_percent": float(pending["weekly"])}
        # New opt-in planned check; the default legacy gate still defers at 90%.
        reasons = providers._usable(record, ("telemetry_fresh",), now, weekly_plan=weekly_plan)
        if reasons:
            return _out("defer", "provider_gate_closed", reasons=reasons)
        details = {}
        for kind in WINDOWS:
            ceiling = Decimal(100) - Decimal(str(providers.window_reserve(kind)))
            total = used[kind] + pending[kind] + sum(amounts[kind].values())
            details[kind] = {"used_pp": float(used[kind]), "held_pp": float(pending[kind]),
                             "requested_pp": float(sum(amounts[kind].values())),
                             "ceiling_pp": float(ceiling), "remaining_pp": float(ceiling - total)}
            if used[kind] >= ceiling or total > ceiling:
                return _out("defer", kind + "_capacity_insufficient", windows=details)
        return _out("capacity_candidate", "complete_native_window_plan_fits",
                    provider=provider, account_id=account, resets=resets, windows=details)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        return _out("defer", "invalid_or_unverified_capacity", detail=str(exc))


def reserve(journal, reservation_id, mission_digest, record, request, now=None):
    """Persist a full capacity hold with CAS; never admits or starts an agent.

    A conflicting append defers rather than retrying from an old snapshot.
    Release is intentionally not implemented until reconciliation is integrated.
    """
    if (not isinstance(reservation_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", reservation_id)
            or not isinstance(mission_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", mission_digest)):
        return _out("defer", "reservation_identity_invalid")
    event_id = "budget:reserve:" + reservation_id
    try:
        events = journal.read()
        if any(event["event_id"] == event_id for event in events):
            return _out("defer", "reservation_already_exists")
        holds = [event["payload"] for event in events if event["kind"] == EVENT]
        decision = evaluate(record, request, holds, now)
        if decision["decision"] != "capacity_candidate":
            return decision
        payload = {"mission_digest": mission_digest, "provider": decision["provider"],
                   "account_id": decision["account_id"], "windows": decision["resets"],
                   "plan": request, "sampled_at": record["budget"]["sampled_at"],
                   "source_ref": record["budget"]["source_ref"]}
        entry = journal.append(event_id=event_id, kind=EVENT, payload=payload,
                               expected_tip=events[-1]["digest"])
        return _out("held", "logical_reservation_recorded", record=entry["event"])
    except (OSError, JournalError, ValueError, TypeError, KeyError) as exc:
        # Append may have persisted before a failed acknowledgement: reconcile.
        return _out("defer", "journal_conflict_or_reconciliation_required", detail=str(exc))
