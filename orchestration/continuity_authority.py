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
from decimal import Decimal
from copy import deepcopy
from datetime import datetime, timezone

from continuity_journal import JournalError
import budget_capacity
import providers
import recovery_policy
import resource_policy
import quality_gate

IDENTITY = {"repository", "host", "checkout_id", "worktree", "owner",
            "generation", "revision", "scope", "provider", "account_id"}
PREFIX = "ec:"
MAX_ARTIFACT = 1_048_576
OPS = {"publish", "reserve", "retry", "consume", "pause", "resume", "continue", "finish", "stop", "uncertain", "reconcile", "invalidate"}
CLAIM_KINDS = {"ec:reserve", "ec:retry"}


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
    required = {"mission_id", "mission_digest", "activities", "budget_cap_pp", "resource_requirements", "quality_requirements", "environment", "mission_scope"}
    if not isinstance(plan, dict) or set(plan) not in (required, required | {"roles"},
                                                       required | {"roles", "root_failover"}):
        raise ValueError("invalid plan")
    if "roles" in plan:
        roles = plan["roles"]
        if (not isinstance(roles, dict) or set(roles) != {"root", "executor", "reviewer"}
                or not all(ident(v) for v in roles.values()) or len(set(roles.values())) != 3):
            raise ValueError("distinct pinned root, executor and reviewer required")
    if "root_failover" in plan:
        validate_root_policy(plan)
    if not ident(plan["mission_id"]) or not (isinstance(plan["mission_digest"], str) and re.fullmatch(r"sha256:[a-f0-9]{64}", plan["mission_digest"])):
        raise ValueError("invalid mission identity")
    scope = plan["mission_scope"]
    if (not isinstance(scope, list) or not scope or not all(isinstance(s, str) and s and providers.norm_scope(s) == s and s != ".." and not s.startswith("../") for s in scope)
            or scope != sorted(set(scope))):
        raise ValueError("canonical mission scope required")
    caps = plan["budget_cap_pp"]
    if not isinstance(caps, dict) or set(caps) != set(budget_capacity.WINDOWS):
        raise ValueError("complete cumulative mission caps required")
    if any(budget_capacity._pp(v) <= 0 for v in caps.values()):
        raise ValueError("mission caps must be positive")
    resource_requirements = plan["resource_requirements"]
    if (not isinstance(resource_requirements, dict)
            or resource_requirements.get("mission_digest") != plan["mission_digest"]
            or not isinstance(plan["environment"], str) or not plan["environment"].strip()):
        raise ValueError("resource and environment binding required")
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
    quality = plan["quality_requirements"]
    if (not isinstance(quality, dict) or set(quality) != set(deps)
            or any(not isinstance(v, list) or not v for v in quality.values())):
        raise ValueError("quality matrix required for every activity")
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
             "activities": {i: {"state": "pending", "claim": None, "attempts": [], "circuit_open": False, "continuations": []} for i in deps},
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
        if op in ("reserve", "retry"):
            expected_state = "pending" if op == "reserve" else "failed"
            expected_attempt = 1 if op == "reserve" else 2
            if (activity["state"] != expected_state or activity["circuit_open"]
                    or p["attempt"] != expected_attempt or p["round"] != 1
                    or len(activity["attempts"]) != expected_attempt - 1):
                raise ValueError("non-monotone reservation history")
            activity["attempts"].append(p)
            activity.update(state="reserved", claim=p)
        elif op == "consume":
            if activity["state"] != "reserved" or p["claim_id"] != activity["claim"]["claim_id"]:
                raise ValueError("invalid start history")
            activity["state"] = "running"
            activity["last_start"] = event["digest"]
        elif op == "pause":
            if activity["state"] != "running" or p["claim_id"] != activity["claim"]["claim_id"]:
                raise ValueError("invalid pause history")
            activity["state"] = "paused"
            activity["last_pause"] = {**p, "event_digest": event["digest"]}
        elif op == "continue":
            if (activity["state"] != "paused" or p["claim_id"] != activity["claim"]["claim_id"]
                    or p["boundary_digest"] != activity["last_pause"]["event_digest"]
                    or p["boundary_digest"] in activity["continuations"]):
                raise ValueError("invalid continuation history")
            activity["continuations"].append(p["boundary_digest"])
            activity["state"] = "running"
            activity["last_start"] = event["digest"]
        elif op in ("finish", "uncertain", "reconcile"):
            if activity["claim"] is None or p["claim_id"] != activity["claim"]["claim_id"]:
                raise ValueError("invalid result claim history")
            if op == "reconcile":
                unresolved = activity["state"] == "uncertain" or (
                    activity["state"] == "failed" and activity["last_failure"].get("effect") == "uncertain")
                if (not unresolved or p["start_digest"] != activity["last_start"]
                        or p["boundary_digest"] != activity["last_failure_digest"]):
                    raise ValueError("invalid reconciliation history")
                if p["verdict"] == "no_effect":
                    if (activity["state"] != "uncertain" or state["stopped"]
                            or activity.get("uncertain_recovery_claim") == p["claim_id"]
                            or activity["last_failure"].get("failure_kind") in recovery_policy.SECURITY):
                        raise ValueError("invalid uncertain continuation history")
                    activity["uncertain_recovery_claim"] = p["claim_id"]
                    activity["state"] = "paused"
                    activity["last_pause"] = {**p, "event_digest": event["digest"]}
                    continue
                if p["verdict"] not in ("passed", "failed"):
                    raise ValueError("invalid reconciled verdict")
            elif activity["state"] != "running":
                raise ValueError("invalid result history")
            activity["state"] = p["verdict"]
            if op in ("finish", "reconcile"):
                activity["result_manifest"] = p.get("accepted_manifest", p["manifest"])
            if p["verdict"] != "passed":
                state["failures"].append(p)
                activity["last_failure"] = p
                activity["last_failure_digest"] = event["digest"]
                if (activity["claim"]["attempt"] >= 2 or p["verdict"] == "uncertain"
                        or p.get("failure_kind") in recovery_policy.SECURITY):
                    activity["circuit_open"] = True
                if p.get("failure_kind") in recovery_policy.SECURITY:
                    state["stopped"] = True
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


ROOT_ROTATION = "root:rotate"
ROOT_FAILURES = frozenset({"provider_quota_exhausted", "provider_unavailable", "root_process_lost"})


def validate_root_policy(plan):
    """Explicit, immutable, cross-provider root candidates; no automatic spend."""
    rows = plan["root_failover"]
    roles = plan["roles"]
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError("at least two preauthorized root candidates required")
    ids, provider_names = set(), set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"id", "provider", "account_id", "budget"}
                or not ident(row["id"]) or not ident(row["account_id"])
                or row["provider"] not in ("claude", "codex")
                or row["id"] in ids or row["provider"] in provider_names
                or row["id"] in (roles["executor"], roles["reviewer"])):
            raise ValueError("invalid or shared-provider root candidate")
        budget_capacity._plan(row["budget"])
        ids.add(row["id"])
        provider_names.add(row["provider"])
    if rows[0]["id"] != roles["root"]:
        raise ValueError("initial root must match first candidate")


def root_epoch(events, plan):
    """Reconstruct the sole synthetic controller from the same authority journal."""
    roles = plan.get("roles")
    if roles is None:
        return None
    policy = plan.get("root_failover")
    state = {"id": roles["root"], "epoch": 0}
    for event in events:
        if event["kind"] != ROOT_ROTATION:
            continue
        payload = event["payload"]
        if payload.get("mission_id") != plan["mission_id"]:
            continue
        index = state["epoch"] + 1
        if (not policy or index >= len(policy)
                or payload.get("plan_digest") != digest(plan)
                or payload.get("previous") != state
                or payload.get("next") != {"id": policy[index]["id"], "epoch": index}):
            raise ValueError("invalid root authority history")
        state = payload["next"]
    return state


class OfflineAuthority:
    def __init__(self, journal, evidence_root, observe, clock=None):
        self.journal = journal
        self.root = Path(evidence_root)
        self.observe = observe
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def rotate_root(self, plan, request_id, observe):
        """Offline supervisor transaction. Never launches or authorizes a provider.

        Observe is an independent trusted-controller fixture, not root output.
        The old root must be fenced and children quiesced before transfer. Claims,
        budgets, roles and immutable mission scope remain in the existing journal.
        """
        try:
            graph(plan)
            if "root_failover" not in plan or not ident(request_id):
                return _result("reject", "root_failover_not_configured")
            event_id = "root:rotate:" + plan["mission_id"] + ":" + request_id

            def decide(events):
                def defer(reason):
                    return _result("defer", reason), None

                if any(e["event_id"] == event_id for e in events):
                    return defer("root_rotation_already_recorded")
                state = project(events, plan)
                current = root_epoch(events, plan)
                index = current["epoch"] + 1
                if state["stopped"] or state["checkpoint"] is None:
                    return defer("mission_stopped_or_checkpoint_missing")
                if index >= len(plan["root_failover"]):
                    return defer("no_preauthorized_root_remaining")
                candidate = plan["root_failover"][index]
                verify_manifest(self.root, state["checkpoint"])
                # Never erase or reissue active claims on rotation. The new root
                # must reconcile them using existing authority operations.
                context = {"mission_id": plan["mission_id"], "plan_digest": digest(plan),
                           "journal_tip": events[-1]["digest"],
                           "checkpoint_digest": digest(state["checkpoint"]),
                           "activity_digest": digest(state["activities"]),
                           "previous": current, "candidate_id": candidate["id"]}
                fact = observe(deepcopy(context))
                now = self.clock()
                if (not isinstance(fact, dict)
                        or fact.get("source") != "trusted_offline_fixture"
                        or fact.get("context_digest") != digest(context)):
                    return defer("supervisor_observation_unverified")
                checked = providers._aware(fact.get("checked_at"))
                if checked is None or not 0 <= (now - checked).total_seconds() <= 60:
                    return defer("supervisor_observation_stale")
                if (fact.get("security_violation") is not False
                        or fact.get("failure_kind") not in ROOT_FAILURES):
                    return defer("root_failure_not_eligible")
                if any(fact.get(k) is not True for k in
                       ("old_root_fenced", "children_quiescent", "authorization_verified",
                        "candidate_identity_verified")):
                    return defer("root_fencing_or_authorization_unverified")
                proof = fact.get("manifest")
                verify_manifest(self.root, proof)
                if not set(proof.values()).isdisjoint(state["checkpoint"].values()):
                    return defer("independent_supervisor_evidence_required")
                capacity = budget_capacity.evaluate(
                    fact.get("provider_record"), candidate["budget"],
                    budget_capacity.active_holds(events).values(), now)
                if (capacity["decision"] != "capacity_candidate"
                        or capacity.get("provider") != candidate["provider"]
                        or capacity.get("account_id") != candidate["account_id"]):
                    return defer("replacement_capacity_unverified")
                # Historical holds remain cumulative, including released holds.
                for kind in budget_capacity.WINDOWS:
                    consumed = sum((sum(budget_capacity._plan(e["payload"]["plan"])[kind].values())
                                    for e in events if e["kind"] == budget_capacity.EVENT
                                    and e["payload"].get("mission_digest") == plan["mission_digest"]),
                                   Decimal(0))
                    requested = sum(budget_capacity._plan(candidate["budget"])[kind].values())
                    if consumed + requested > budget_capacity._pp(plan["budget_cap_pp"][kind]):
                        return defer("cumulative_mission_cap_exceeded")
                next_root = {"id": candidate["id"], "epoch": index}
                payload = {**context, "next": next_root, "failure_kind": fact["failure_kind"],
                           "manifest": proof, "checked_at": fact["checked_at"],
                           "capacity": capacity}
                return (_result("rotated", "synthetic_root_authority_transferred",
                                root=next_root),
                        (event_id, ROOT_ROTATION, payload))

            return self.journal.transact(decide)
        except (JournalError, OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return _result("reject", "invalid_or_unverified_root_transition")

    def apply(self, plan, operation, request_id, identity, activity=None,
              manifest=None, reservation_id=None, claim_id=None, verdict=None, boundary_digest=None):
        """Serialize all decisions with stop, invalidation and durable start.

        The callback is evaluated on the current operation under the lock.
        No caller can supply a replacement state or attempt number.
        A replay acknowledges history; only a new synthetic consume records start.
        """
        try:
            deps = graph(plan)
            if operation not in OPS or not ident(request_id) or not identity_ok(identity):
                return _result("reject", "invalid_request")
            roles = plan.get("roles")
            if roles is not None and identity["owner"] != roles["executor"]:
                return _result("reject", "executor_not_assigned")
            if identity["scope"] != plan["mission_scope"]:
                return _result("reject", "identity_outside_canonical_mission_scope")
            if operation not in ("publish", "stop") and activity not in deps:
                return _result("reject", "unknown_activity")
            stable = {"mission_id": plan["mission_id"], "plan_digest": digest(plan),
                      "operation": operation, "identity": identity, "activity": activity,
                      "manifest": manifest, "reservation_id": reservation_id,
                      "claim_id": claim_id, "verdict": verdict, "boundary_digest": boundary_digest}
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
                observation = self.observe(operation, deepcopy(identity), activity,
                                           deepcopy(stable), deepcopy(state["checkpoint"]))
                if (not isinstance(observation, dict) or observation.get("identity") != identity
                        or observation.get("source") != "trusted_offline_fixture"
                        or observation.get("request_digest") != digest(stable)
                        or observation.get("checkpoint_digest") != digest(state["checkpoint"])):
                    return answer("defer", "verified_identity_unavailable")
                if roles is not None:
                    controller = root_epoch(events, plan)
                    if observation.get("controller_id") != controller["id"]:
                        return answer("defer", "root_identity_unverified")
                    if "root_failover" in plan and (
                            type(observation.get("controller_epoch")) is not int
                            or observation["controller_epoch"] != controller["epoch"]):
                        return answer("defer", "root_epoch_unverified")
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
                if operation == "pause":
                    if old:
                        return answer("defer", "pause_already_recorded")
                    if (entry["state"] != "running" or claim_id != entry["claim"]["claim_id"]):
                        return answer("reject", "pause_not_bound_to_running_claim")
                    if (observation.get("quiescent") is not True
                            or observation.get("boundary_verified") is not True
                            or observation.get("effect_reconciled") is not True):
                        return answer("defer", "safe_continuation_boundary_unverified")
                    verify_manifest(self.root, manifest)
                    return record("paused", "same_attempt_checkpoint_published",
                                  {"request_digest": digest(stable)})
                if operation in ("finish", "uncertain", "reconcile"):
                    if old:
                        return answer("defer", "result_already_recorded")
                    if entry["claim"] is None or claim_id != entry["claim"]["claim_id"]:
                        return answer("reject", "result_not_bound_to_claim")
                    if operation == "reconcile":
                        unresolved = entry["state"] == "uncertain" or (
                            entry["state"] == "failed" and entry["last_failure"].get("effect") == "uncertain")
                        if not unresolved or boundary_digest != entry["last_failure_digest"]:
                            return answer("reject", "reconciliation_not_bound_to_uncertainty")
                        effect = observation.get("reconciled_effect")
                        if (observation.get("quiescent") is not True
                                or observation.get("reconciliation_verified") is not True
                                or observation.get("authorization_verified") is not True
                                or observation.get("reconciled_start") != entry["last_start"]
                                or observation.get("reconciled_failure") != entry["last_failure_digest"]
                                or observation.get("result_verified") is not True):
                            return answer("defer", "external_effect_not_reconciled")
                        verify_manifest(self.root, manifest)
                        previous = entry["last_failure"].get("manifest") or {}
                        if not set(manifest.values()).isdisjoint(previous.values()):
                            return answer("defer", "new_reconciliation_evidence_required")
                        security = entry["last_failure"].get("failure_kind") in recovery_policy.SECURITY
                        if verdict == "no_effect":
                            if (effect != "none_proven" or state["stopped"] or security
                                    or entry["state"] != "uncertain"
                                    or entry.get("uncertain_recovery_claim") == claim_id
                                    or activity in state["invalidated"]):
                                return answer("defer", "same_attempt_continuation_not_safe")
                            return record("paused", "uncertain_effect_proven_absent",
                                          {"request_digest": digest(stable), "start_digest": entry["last_start"],
                                           "effect": "none_proven"})
                        if (verdict not in ("passed", "failed") or effect not in ("observed", "none_proven")
                                or (verdict == "passed" and (effect != "observed" or security))):
                            return answer("defer", "verified_terminal_effect_required")
                    elif entry["state"] != "running":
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
                    details = {"request_digest": digest(stable)}
                    if operation == "uncertain":
                        kind = observation.get("failure_kind")
                        details["failure_kind"] = kind if isinstance(kind, str) and kind in recovery_policy.SECURITY else "effect_uncertain"
                        details["effect"] = "uncertain"
                    if operation == "reconcile":
                        details["start_digest"] = entry["last_start"]
                        details["reconciled_effect"] = observation["reconciled_effect"]
                    if verdict == "passed":
                        quality = observation.get("quality_evidence")
                        quality_result = quality_gate.assess(
                            plan["quality_requirements"][activity], quality,
                            revision=identity["revision"], environment=plan["environment"],
                            executor=identity["owner"], verify=lambda m: verify_manifest(self.root, m), now=now)
                        if quality_result["verdict"] != "PASS":
                            return answer("defer", "quality_gate_not_passed", quality=quality_result)
                        accepted = dict(manifest)
                        proof_manifests = [quality["run_manifest"], quality["review"]["manifest"]]
                        proof_manifests += [row["mutation"]["manifest"] for row in quality["criteria"]
                                            if row.get("mutation") is not None
                                            and any(req["criterion"] == row["criterion"] and req["mutation_required"]
                                                    for req in plan["quality_requirements"][activity])]
                        for proof in proof_manifests:
                            for path, expected in proof.items():
                                if path in accepted and accepted[path] != expected:
                                    return answer("reject", "conflicting_accepted_artifact")
                                accepted[path] = expected
                        verify_manifest(self.root, accepted)
                        if roles is not None:
                            from evidence_handoff import prepare_bound
                            review = quality["review"]
                            handoff = observation.get("review_handoff")
                            # Reviewer sees the executor proof index, not its own verdict.
                            expected_artifacts = dict(manifest)
                            for proof in [quality["run_manifest"]] + proof_manifests[2:]:
                                expected_artifacts.update(proof)
                            prepared = prepare_bound(
                                handoff, self.root, plan=plan, claim_id=claim_id,
                                revision=identity["revision"], activity=activity,
                                expected_artifacts=expected_artifacts)
                            if (prepared["status"] != "INDEX_READY"
                                    or review.get("reviewer") != roles["reviewer"]
                                    or review.get("claim_id") != claim_id
                                    or review.get("plan_digest") != digest(plan)
                                    or review.get("handoff_digest") != prepared.get("digest")
                                    or not set(review["manifest"].values()).isdisjoint(expected_artifacts.values())):
                                return answer("defer", "assigned_independent_review_not_bound")
                            details["review_handoff"] = prepared["handoff"]
                        details["accepted_manifest"] = accepted
                        details["quality_evidence"] = quality
                    if verdict == "failed":
                        kind = observation.get("failure_kind")
                        details["failure_kind"] = kind if isinstance(kind, str) and kind in recovery_policy.KINDS else "unknown"
                        details["effect"] = observation.get("effect") if observation.get("effect") in ("not_started", "none_proven") else "uncertain"
                        if details["failure_kind"] in recovery_policy.SECURITY:
                            details["effect"] = "uncertain"
                        if operation == "reconcile":
                            details["failure_kind"] = entry["last_failure"].get("failure_kind", "effect_uncertain")
                            details["effect"] = observation["reconciled_effect"]
                    return record("recorded", "result_preserved", details)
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
                resource_result = resource_policy.assess(plan["resource_requirements"], observation.get("resources"), now)
                if resource_result["verdict"] != "PASS":
                    return answer("defer", "resource_gate_not_passed", resources=resource_result)
                # Serialize active claims on this account; external work remains
                # an integration gate. Reservations are never released here.
                for other in state["activities"].values():
                    if other is not entry and (other["state"] in ("reserved", "running", "paused", "uncertain")
                                               or (other["state"] == "failed" and other["last_failure"].get("effect") == "uncertain")):
                        return answer("defer", "another_activity_holds_claim")
                # Other missions share the journal. Default to one active
                # claim per provider/account and reject overlapping worktrees.
                released = {e["payload"].get("reservation_event") for e in events if e["kind"] == budget_capacity.RELEASE}
                terminal = {e["payload"].get("claim_id") for e in events
                            if e["kind"] in (PREFIX + "finish", PREFIX + "reconcile")
                            and (e["payload"].get("verdict") == "passed"
                                 or (e["payload"].get("verdict") == "failed"
                                     and (e["payload"].get("effect") in ("not_started", "none_proven")
                                          or e["kind"] == PREFIX + "reconcile")))}
                terminal |= {e["payload"]["claim_id"] for e in events if e["kind"] in CLAIM_KINDS
                             and "budget:reserve:" + e["payload"]["reservation_id"] in released}
                for event in events:
                    if event["kind"] not in CLAIM_KINDS:
                        continue
                    claim = event["payload"]
                    if claim["claim_id"] in terminal or claim["mission_id"] == plan["mission_id"]:
                        continue
                    other = claim["identity"]
                    same_account = (other["provider"], other["account_id"]) == (identity["provider"], identity["account_id"])
                    same_checkout = (other["host"], other["repository"], other["checkout_id"]) == (
                        identity["host"], identity["repository"], identity["checkout_id"])
                    shared_path = other["host"] == identity["host"] and (
                        Path(other["worktree"].casefold()) == Path(identity["worktree"].casefold())
                        or Path(other["worktree"].casefold()) in Path(identity["worktree"].casefold()).parents
                        or Path(identity["worktree"].casefold()) in Path(other["worktree"].casefold()).parents)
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
                    if (e["kind"] in CLAIM_KINDS and e["payload"].get("reservation_id") == reservation_id
                            and e["payload"].get("claim_id") != (entry["claim"] or {}).get("claim_id")):
                        return answer("defer", "capacity_hold_already_bound")
                holds = [h for eid, h in active_holds.items() if eid != reservation_event]
                current_plan = budget_capacity.remaining_work(hold, observation.get("provider_record"))
                if current_plan is None:
                    return answer("defer", "original_budget_consumed_or_window_changed")
                capacity = budget_capacity.evaluate(observation.get("provider_record"), current_plan, holds, now)
                if (capacity["decision"] != "capacity_candidate"
                        or capacity["resets"] != hold["windows"]
                        or (capacity["provider"], capacity["account_id"]) != (hold["provider"], hold["account_id"])):
                    return answer("defer", "capacity_no_longer_eligible")
                # A mission cap counts every allocation, including reconciled
                # holds. It cannot be reset by a window renewal or new key.
                allocated = {kind: Decimal(0) for kind in budget_capacity.WINDOWS}
                for event in events:
                    if event["kind"] != budget_capacity.EVENT or event["payload"].get("mission_digest") != plan["mission_digest"]:
                        continue
                    amounts = budget_capacity._plan(event["payload"]["plan"])
                    for kind in allocated:
                        allocated[kind] += sum(amounts[kind].values())
                if any(allocated[k] > budget_capacity._pp(plan["budget_cap_pp"][k]) for k in allocated):
                    return answer("defer", "cumulative_mission_cap_exceeded")
                if operation in ("reserve", "retry"):
                    if old:
                        if entry["state"] == "reserved" and entry["claim"]["claim_id"] == old["payload"]["claim_id"]:
                            return answer("resume", "same_unconsumed_reservation",
                                          claim_id=entry["claim"]["claim_id"])
                        return answer("defer", "reservation_already_consumed_or_terminal")
                    expected = "pending" if operation == "reserve" else "failed"
                    if entry["state"] != expected or entry["circuit_open"]:
                        return answer("defer", "activity_not_eligible_or_circuit_open")
                    attempt = 1
                    if operation == "retry":
                        failure = entry["last_failure"]
                        if (len(entry["attempts"]) != 1 or failure.get("failure_kind") not in
                                recovery_policy.RECOVERABLE | {"test_failed"}
                                or failure.get("effect") not in ("not_started", "none_proven")
                                or observation.get("recovery_verified") is not True
                                or observation.get("quiescent") is not True):
                            return answer("defer", "causal_retry_not_verified")
                        if ("budget:reserve:" + entry["claim"]["reservation_id"]) in active_holds:
                            return answer("defer", "previous_budget_not_reconciled")
                        verify_manifest(self.root, failure["manifest"])
                        verify_manifest(self.root, manifest)
                        if not set(manifest.values()).isdisjoint(failure["manifest"].values()):
                            return answer("defer", "repair_must_be_new_evidence")
                        attempt = 2
                    claim = digest({"event_id": event_id, "identity": identity, "plan": digest(plan), "activity": activity})
                    result, spec = record("admit", "synthetic_claim_reserved",
                                          {"claim_id": claim, "attempt": attempt, "round": 1,
                                           "request_digest": digest(stable)})
                    return {**result, "claim_id": claim}, spec
                if operation in ("resume", "continue"):
                    if (entry["state"] != "paused" or claim_id != entry["claim"]["claim_id"]
                            or reservation_id != entry["claim"]["reservation_id"]):
                        return answer("defer", "no_current_paused_claim")
                    pause = entry["last_pause"]
                    if boundary_digest != pause["event_digest"] or boundary_digest in entry["continuations"]:
                        return answer("reject", "continuation_boundary_mismatch")
                    verify_manifest(self.root, pause["manifest"])
                    if (observation.get("quiescent") is not True
                            or observation.get("boundary_verified") is not True
                            or observation.get("effect_reconciled") is not True):
                        return answer("defer", "continuation_boundary_not_current")
                    if operation == "resume":
                        return answer("resume", "same_attempt_continuation_candidate",
                                      claim_id=claim_id, boundary_digest=boundary_digest)
                    if old:
                        return answer("defer", "continuation_already_consumed")
                    return record("start_recorded", "synthetic_single_use_continuation",
                                  {"request_digest": digest(stable)})
                if old or entry["state"] != "reserved":
                    return answer("defer", "start_already_consumed_or_not_reserved")
                if claim_id != entry["claim"]["claim_id"] or reservation_id != entry["claim"]["reservation_id"]:
                    return answer("reject", "claim_identity_mismatch")
                if entry["claim"]["attempt"] == 2:
                    verify_manifest(self.root, entry["claim"]["manifest"])
                    verify_manifest(self.root, entry["last_failure"]["manifest"])
                return record("start_recorded", "synthetic_single_use_start",
                              {"request_digest": digest(stable)})

            return self.journal.transact(decide)
        except (JournalError, OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            return _result("reject", "invalid_or_unverifiable_state", detail=str(exc))
