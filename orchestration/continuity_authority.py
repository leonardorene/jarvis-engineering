"""EC01 offline transition kernel.

No live executor adapter is shipped. The observation callback belongs to the
trusted controller, not to the agent or a caller-supplied JSON snapshot. This
kernel records synthetic starts only. Native use requires an authenticated
adapter, mandatory containment, budget reconciliation and release approval.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
from datetime import datetime, timezone

from continuity_journal import JournalError
import budget_capacity
import providers

IDENTITY = {"repository", "host", "checkout_id", "worktree", "owner",
            "generation", "revision", "scope", "provider", "account_id"}
PREFIX = "ec:"
MAX_ARTIFACT = 1_048_576
OPS = {"publish", "reserve", "consume", "finish", "stop", "uncertain", "invalidate"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def ident(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9._-]{1,128}", value))


def identity_ok(value):
    if not isinstance(value, dict) or set(value) != IDENTITY:
        return False
    if not all(isinstance(value[k], str) and value[k].strip() == value[k] and value[k]
               for k in IDENTITY - {"generation", "scope"}):
        return False
    scopes = value["scope"]
    return (type(value["generation"]) is int and value["generation"] > 0
            and isinstance(scopes, list) and bool(scopes)
            and all(isinstance(s, str) and s and providers.norm_scope(s) == s and s != ".." and not s.startswith("../") for s in scopes)
            and len(scopes) == len(set(scopes)) and scopes == sorted(scopes)
            and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", value["revision"]) is not None
            and Path(value["worktree"]).is_absolute()
            and str(Path(value["worktree"])) == value["worktree"]
            and ".." not in Path(value["worktree"]).parts
            and value["provider"] in ("codex", "claude"))


def graph(plan):
    """Validate an immutable activity DAG; do not accept caller snapshots."""
    if not isinstance(plan, dict) or set(plan) != {"mission_id", "mission_digest", "activities"}:
        raise ValueError("invalid plan")
    if not ident(plan["mission_id"]) or not sha(plan["mission_digest"]):
        raise ValueError("invalid mission identity")
    rows = plan["activities"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty activity graph")
    deps = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "depends_on"} or not ident(row["id"]):
            raise ValueError("invalid activity")
        d = row["depends_on"]
        if (row["id"] in deps or not isinstance(d, list) or not all(ident(x) for x in d)
                or len(d) != len(set(d))):
            raise ValueError("duplicate activity or dependency")
        deps[row["id"]] = set(d)
    if any(not d <= deps.keys() for d in deps.values()):
        raise ValueError("unknown dependency")
    remaining = dict(deps)
    while remaining:
        ready = {i for i, d in remaining.items() if not d}
        if not ready:
            raise ValueError("cyclic activity graph")
        remaining = {i: d - ready for i, d in remaining.items() if i not in ready}
    return deps


def artifact_digest(root, relative):
    """Hash exact bytes via descriptor-relative no-follow traversal.

    Root is a trusted controller directory, not an agent-selected path.
    This verifies content, not the truth or author of a test result.
    """
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("invalid artifact path")
    p = PurePosixPath(relative)
    if p.is_absolute() or ".." in p.parts or p.as_posix() != relative or relative == ".":
        raise ValueError("artifact escapes root")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in p.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        artifact = os.open(p.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(artifact, "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ARTIFACT:
                raise ValueError("invalid artifact type or size")
            data = file.read(MAX_ARTIFACT + 1)
            after = os.fstat(file.fileno())
            if len(data) > MAX_ARTIFACT or (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError("artifact changed during verification")
            return hashlib.sha256(data).hexdigest()
    finally:
        os.close(fd)


def verify_manifest(root, manifest):
    if not isinstance(manifest, dict) or not manifest:
        raise ValueError("empty checkpoint manifest")
    for path, expected in sorted(manifest.items()):
        if not sha(expected) or artifact_digest(root, path) != expected:
            raise ValueError("checkpoint artifact mismatch: " + path)


def _result(decision, reason, **extra):
    return {"decision": decision, "reason": reason, "authorizes_execution": False,
            "mode": "offline", **extra}


def project(events, plan):
    deps = graph(plan)
    state = {"checkpoint": None, "identity": None, "stopped": False,
             "activities": {i: {"state": "pending", "claim": None} for i in deps},
             "failures": [], "invalidated": []}
    for event in events:
        if not event["kind"].startswith(PREFIX):
            continue
        p = event["payload"]
        if p.get("mission_id") != plan["mission_id"]:
            continue
        if p.get("plan_digest") != digest(plan):
            raise ValueError("mission identity reused with different plan")
        op = event["kind"][len(PREFIX):]
        if op == "publish":
            if state["checkpoint"] is not None:
                raise ValueError("duplicate initial checkpoint")
            state["identity"] = p["identity"]
            state["checkpoint"] = p["manifest"]
            continue
        if op == "stop":
            state["stopped"] = True
            continue
        activity = state["activities"][p["activity"]]
        if op == "reserve":
            if activity["state"] != "pending":
                raise ValueError("non-monotone reservation history")
            activity.update(state="reserved", claim=p)
        elif op == "consume":
            if activity["state"] != "reserved" or p["claim_id"] != activity["claim"]["claim_id"]:
                raise ValueError("invalid start history")
            activity["state"] = "running"
        elif op in ("finish", "uncertain"):
            if activity["state"] != "running" or p["claim_id"] != activity["claim"]["claim_id"]:
                raise ValueError("invalid result history")
            activity["state"] = p["verdict"]
            if op == "finish":
                activity["result_manifest"] = p["manifest"]
            if p["verdict"] != "passed":
                state["failures"].append(p)
        elif op == "invalidate":
            if activity["state"] != "passed":
                raise ValueError("invalid proof history")
            affected = {p["activity"]}
            while True:
                expanded = affected | {i for i, d in deps.items() if d & affected}
                if expanded == affected:
                    break
                affected = expanded
            for i in affected:
                if i not in state["invalidated"]:
                    state["invalidated"].append(i)
        else:
            raise ValueError("unknown continuity event")
    return state


class OfflineAuthority:
    def __init__(self, journal, evidence_root, observe, clock=None):
        self.journal = journal
        self.root = Path(evidence_root)
        self.observe = observe
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def apply(self, plan, operation, request_id, identity, activity=None,
              manifest=None, reservation_id=None, claim_id=None, verdict=None):
        """Serialize all decisions with stop, invalidation and durable start.

        The callback is evaluated on the current operation under the lock.
        No caller can supply a replacement state or attempt number.
        A replay acknowledges history; only a new synthetic consume records start.
        """
        try:
            deps = graph(plan)
            if operation not in OPS or not ident(request_id) or not identity_ok(identity):
                return _result("reject", "invalid_request")
            if operation not in ("publish", "stop") and activity not in deps:
                return _result("reject", "unknown_activity")
            stable = {"mission_id": plan["mission_id"], "plan_digest": digest(plan),
                      "operation": operation, "identity": identity, "activity": activity,
                      "manifest": manifest, "reservation_id": reservation_id,
                      "claim_id": claim_id, "verdict": verdict}
            event_id = PREFIX + plan["mission_id"] + ":" + request_id

            def decide(events):
                def answer(decision, reason, **extra):
                    return _result(decision, reason, **extra), None

                def record(decision, reason, payload):
                    return (_result(decision, reason),
                            (event_id, PREFIX + operation, {**stable, **payload}))

                state = project(events, plan)
                old = next((e for e in events if e["event_id"] == event_id), None)
                if old and any(old["payload"].get(k) != v for k, v in stable.items()
                               if k not in ("claim_id",)):
                    return answer("reject", "idempotency_identity_conflict")
                if old and old["payload"].get("request_digest") != digest(stable):
                    return answer("reject", "idempotency_identity_conflict")
                if state["identity"] is not None and state["identity"] != identity:
                    return answer("reject", "identity_changed")
                observation = self.observe(operation, identity, activity)
                if (not isinstance(observation, dict) or observation.get("identity") != identity
                        or observation.get("source") != "trusted_offline_fixture"):
                    return answer("defer", "verified_identity_unavailable")
                now = self.clock()
                checked = providers._aware(observation.get("checked_at"))
                until = providers._aware(observation.get("valid_until"))
                if (checked is None or until is None or not checked <= now < until
                        or (now - checked).total_seconds() > 900
                        or (until - checked).total_seconds() > 3600):
                    return answer("defer", "observation_stale")
                if operation == "stop":
                    if old or state["stopped"]:
                        return answer("defer", "already_stopped")
                    return record("stopped", "stop_recorded", {"request_digest": digest(stable)})
                if operation == "publish":
                    if old:
                        verify_manifest(self.root, state["checkpoint"])
                        return answer("defer", "checkpoint_already_published")
                    if state["checkpoint"] is not None or state["stopped"]:
                        return answer("defer", "publication_not_allowed")
                    if observation.get("ownership_verified") is not True:
                        return answer("defer", "ownership_unverified")
                    verify_manifest(self.root, manifest)
                    return record("published", "checkpoint_anchored", {"request_digest": digest(stable)})
                if state["checkpoint"] is None:
                    return answer("defer", "checkpoint_not_published")
                verify_manifest(self.root, state["checkpoint"])
                entry = state["activities"][activity]
                if operation in ("finish", "uncertain"):
                    if old:
                        return answer("defer", "result_already_recorded")
                    if (entry["state"] != "running" or claim_id != entry["claim"]["claim_id"]):
                        return answer("reject", "result_not_bound_to_running_claim")
                    if operation == "uncertain":
                        if verdict != "uncertain":
                            return answer("reject", "invalid_uncertain_verdict")
                    else:
                        if verdict not in ("passed", "failed") or observation.get("result_verified") is not True:
                            return answer("defer", "result_not_verified")
                        if observation.get("quiescent") is not True:
                            return answer("defer", "process_not_quiescent")
                        verify_manifest(self.root, manifest)
                    return record("recorded", "result_preserved", {"request_digest": digest(stable)})
                if operation == "invalidate":
                    if old or entry["state"] != "passed":
                        return answer("defer", "invalidation_not_applicable")
                    if observation.get("invalidation_verified") is not True:
                        return answer("defer", "invalidation_not_verified")
                    return record("recorded", "proof_invalidated", {"request_digest": digest(stable)})
                if state["stopped"] or activity in state["invalidated"]:
                    return answer("defer", "mission_stopped_or_proof_invalidated")
                if any(state["activities"][d]["state"] != "passed" or d in state["invalidated"]
                       for d in deps[activity]):
                    return answer("defer", "dependency_not_accepted")
                # Revalidate transitive evidence, not only immediate dependency status.
                todo, seen = list(deps[activity]), set()
                while todo:
                    d = todo.pop()
                    if d in seen:
                        continue
                    seen.add(d)
                    if state["activities"][d]["state"] != "passed" or d in state["invalidated"]:
                        return answer("defer", "dependency_not_accepted")
                    verify_manifest(self.root, state["activities"][d]["result_manifest"])
                    todo.extend(deps[d])
                if any(observation.get(k) is not True for k in
                       ("ownership_verified", "isolation_verified", "resources_ready", "authorization_verified")):
                    return answer("defer", "operational_guards_unverified")
                # Serialize active claims on this account; external work remains
                # an integration gate. Reservations are never released here.
                for other in state["activities"].values():
                    if other is not entry and other["state"] in ("reserved", "running", "uncertain"):
                        return answer("defer", "another_activity_holds_claim")
                # Other missions share the journal. Default to one active
                # claim per provider/account and reject overlapping worktrees.
                terminal = {e["payload"].get("claim_id") for e in events
                            if e["kind"] == PREFIX + "finish"}
                for event in events:
                    if event["kind"] != PREFIX + "reserve":
                        continue
                    claim = event["payload"]
                    if claim["claim_id"] in terminal or claim["mission_id"] == plan["mission_id"]:
                        continue
                    other = claim["identity"]
                    same_account = (other["provider"], other["account_id"]) == (identity["provider"], identity["account_id"])
                    same_checkout = (other["host"], other["repository"], other["checkout_id"]) == (
                        identity["host"], identity["repository"], identity["checkout_id"])
                    shared_path = other["host"] == identity["host"] and (
                        Path(other["worktree"]) == Path(identity["worktree"])
                        or Path(other["worktree"]) in Path(identity["worktree"]).parents
                        or Path(identity["worktree"]) in Path(other["worktree"]).parents)
                    scope_conflict = other["repository"] == identity["repository"] and any(
                        providers.scopes_overlap(x, y) for x in other["scope"] for y in identity["scope"])
                    if same_account or same_checkout or shared_path or scope_conflict:
                        return answer("defer", "cross_mission_claim_conflict")
                reservation_event = "budget:reserve:" + str(reservation_id)
                active_holds = budget_capacity.active_holds(events)
                hold = active_holds.get(reservation_event)
                if (hold is None or hold["mission_digest"] != plan["mission_digest"]
                        or (hold["provider"], hold["account_id"]) != (identity["provider"], identity["account_id"])):
                    return answer("defer", "capacity_hold_not_bound")
                for e in events:
                    if (e["kind"] == PREFIX + "reserve" and e["payload"].get("reservation_id") == reservation_id
                            and e["payload"].get("claim_id") != (entry["claim"] or {}).get("claim_id")):
                        return answer("defer", "capacity_hold_already_bound")
                holds = [h for eid, h in active_holds.items() if eid != reservation_event]
                capacity = budget_capacity.evaluate(observation.get("provider_record"), hold["plan"], holds, now)
                if (capacity["decision"] != "capacity_candidate"
                        or capacity["resets"] != hold["windows"]
                        or (capacity["provider"], capacity["account_id"]) != (hold["provider"], hold["account_id"])):
                    return answer("defer", "capacity_no_longer_eligible")
                if operation == "reserve":
                    if old:
                        if entry["state"] == "reserved" and entry["claim"]["claim_id"] == old["payload"]["claim_id"]:
                            return answer("resume", "same_unconsumed_reservation",
                                          claim_id=entry["claim"]["claim_id"])
                        return answer("defer", "reservation_already_consumed_or_terminal")
                    if entry["state"] != "pending":
                        return answer("defer", "activity_not_pending")
                    claim = digest({"event_id": event_id, "identity": identity, "plan": digest(plan), "activity": activity})
                    result, spec = record("admit", "synthetic_claim_reserved",
                                          {"claim_id": claim, "attempt": 1, "round": 1,
                                           "request_digest": digest(stable)})
                    return {**result, "claim_id": claim}, spec
                if old or entry["state"] != "reserved":
                    return answer("defer", "start_already_consumed_or_not_reserved")
                if claim_id != entry["claim"]["claim_id"] or reservation_id != entry["claim"]["reservation_id"]:
                    return answer("reject", "claim_identity_mismatch")
                return record("start_recorded", "synthetic_single_use_start",
                              {"request_digest": digest(stable)})

            return self.journal.transact(decide)
        except (JournalError, OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            return _result("reject", "invalid_or_unverifiable_state", detail=str(exc))
