"""Frozen, bounded H2/B2 experiments, never dispatch or merge authority.

Trusted controllers supply isolated observations and artifact roots. A hash
binds bytes, not correctness or reviewer authenticity. Experimental results
are not policy promotion and cannot bypass current native admission.
"""
from pathlib import PurePosixPath
import re

from continuity_authority import digest, verify_manifest
from providers import provider_identity, _aware

MODES = {"H2", "B2"}
DESIGN = {"experiment_id", "mode", "task_digest", "revision", "suite_digest",
          "environment_digest", "frozen_at", "workers", "limits", "reviewer",
          "criteria", "token_basis"}
WORKER = {"id", "provider", "account_id", "model", "reasoning", "workspace"}
LIMIT = {"tokens", "elapsed_seconds"}
ROW = {"worker", "design_digest", "revision", "suite_digest", "environment_digest",
       "started_at", "ended_at", "outcome", "tokens", "criteria", "manifest",
       "reviewer", "review_verdict", "review_manifest", "writes_observed",
       "proof_class", "candidate_digest", "worker_config", "token_basis"}
OUTCOMES = {"accepted", "failed", "blocked", "timeout"}


def _text(v):
    return isinstance(v, str) and bool(v) and v == v.strip()


def _hash(v, lengths=(64,)):
    return isinstance(v, str) and len(v) in lengths and re.fullmatch(r"[0-9a-f]+", v) is not None


def _integer(v):
    return type(v) is int and 0 <= v <= 2**63-1


def _time(v):
    t = _aware(v)
    if t is None:
        raise ValueError("timezone-aware timestamp required")
    return t


def _path(v):
    if not _text(v) or "\\" in v:
        raise ValueError("invalid workspace")
    p = PurePosixPath(v)
    if not p.is_absolute() or str(p) != v or ".." in p.parts or p == PurePosixPath("/"):
        raise ValueError("noncanonical workspace")
    return PurePosixPath(v.casefold())


def freeze(design):
    if not isinstance(design, dict) or set(design) != DESIGN or design["mode"] not in MODES:
        raise ValueError("invalid experiment design")
    if not _text(design["experiment_id"]) or not _text(design["reviewer"]):
        raise ValueError("missing experiment identity")
    if not all(_hash(design[k]) for k in ("task_digest", "suite_digest", "environment_digest")) or not _hash(design["revision"], (40,64)):
        raise ValueError("experiment must pin task, revision, tests and environment")
    if not _text(design["token_basis"]):
        raise ValueError("comparable token accounting basis required")
    _time(design["frozen_at"])
    criteria = design["criteria"]
    if not isinstance(criteria, list) or not criteria or not all(_text(k) for k in criteria) or len(criteria) != len(set(criteria)):
        raise ValueError("exact nonempty criterion set required")
    workers = design["workers"]
    if not isinstance(workers,list) or len(workers)!=2:
        raise ValueError("initial experiment requires exactly two candidates")
    ids, paths = set(), []
    for w in workers:
        if not isinstance(w,dict) or set(w)!=WORKER or not all(_text(w[k]) for k in WORKER):
            raise ValueError("invalid worker identity")
        if w["id"] in ids or w["id"] == design["reviewer"]:
            raise ValueError("workers and reviewer must be distinct")
        if provider_identity(w["provider"]) not in ("codex","claude"):
            raise ValueError("unverified provider")
        ids.add(w["id"])
        paths.append(_path(w["workspace"]))
    if paths[0]==paths[1] or paths[0] in paths[1].parents or paths[1] in paths[0].parents:
        raise ValueError("overlapping workspaces")
    limits=design["limits"]
    if not isinstance(limits,dict) or set(limits)!=LIMIT or not all(_integer(v) and v>0 for v in limits.values()):
        raise ValueError("positive equal per-worker limits required")
    return {"design_digest":digest(design),"mode":design["mode"],
            "workers":[w["id"] for w in workers],"per_worker_limits":limits,
            "maximum_candidate_tokens":2*limits["tokens"],
            "maximum_serial_candidate_seconds":2*limits["elapsed_seconds"],
            "review_and_controller_budget":"separate_required",
            "execution":"serial_only_until_native_admission",
            "authorizes_execution":False,"auto_apply_policy":False}


def adjudicate(design, observations, evidence_root):
    """Compare at most two reviewed results with identical frozen acceptance.

    H2 selects a diagnosis for a later single writer, not a patch.
    B2 nominates a candidate for a later admission/review, never merges it.
    Both observations are required even if one failed. Missing measurements
    are not zero; an incomplete or mixed-provenance comparison has no winner.
    """
    plan=freeze(design)
    ids=set(plan["workers"])
    configs={w["id"]: w for w in design["workers"]}
    intervals=[]
    if not isinstance(observations,list):
        raise ValueError("observations must be a list")
    seen={}
    for r in observations:
        if not isinstance(r,dict) or set(r)!=ROW or r["worker"] not in ids or r["worker"] in seen:
            raise ValueError("unknown or duplicate observation")
        if any(r[k]!=design[k] for k in ("revision","suite_digest","environment_digest")) or r["design_digest"]!=plan["design_digest"]:
            raise ValueError("observation does not bind frozen experiment")
        if r["worker_config"]!=configs[r["worker"]] or r["token_basis"]!=design["token_basis"]:
            raise ValueError("worker configuration or token accounting drift")
        if r["reviewer"]!=design["reviewer"] or r["review_verdict"] not in ("PASS","FAIL","NOT_RUN"):
            raise ValueError("review binding invalid")
        if r["outcome"] not in OUTCOMES or r["proof_class"] not in ("offline_fixture","native_observed"):
            raise ValueError("invalid outcome or proof class")
        start,end=_time(r["started_at"]),_time(r["ended_at"])
        if not _time(design["frozen_at"])<=start<=end:
            raise ValueError("invalid observation interval")
        intervals.append((start,end))
        if r["tokens"] is not None and not _integer(r["tokens"]):
            raise ValueError("invalid token count")
        if type(r["writes_observed"]) is not bool:
            raise ValueError("write observation required")
        if not isinstance(r["criteria"],dict) or set(r["criteria"])!=set(design["criteria"]) or any(v not in ("PASS","FAIL","NOT_RUN","BLOCKED") for v in r["criteria"].values()):
            raise ValueError("criterion coverage mismatch")
        verify_manifest(evidence_root,r["manifest"])
        if r["review_verdict"]!="NOT_RUN":
            verify_manifest(evidence_root,r["review_manifest"])
            if not set(r["manifest"].values()).isdisjoint(r["review_manifest"].values()):
                raise ValueError("review needs independent evidence")
        if r["candidate_digest"] is not None and (not _hash(r["candidate_digest"]) or r["candidate_digest"] not in r["manifest"].values()):
            raise ValueError("candidate bytes not anchored")
        elapsed=(end-start).total_seconds()
        reasons=[]
        if r["outcome"]!="accepted": reasons.append("not_accepted")
        if r["review_verdict"]!="PASS": reasons.append("review_not_passed")
        if any(v!="PASS" for v in r["criteria"].values()): reasons.append("criteria_not_passed")
        if r["tokens"] is None or r["tokens"]>design["limits"]["tokens"]: reasons.append("token_limit_unknown_or_exceeded")
        if elapsed>design["limits"]["elapsed_seconds"]: reasons.append("time_limit_exceeded")
        if design["mode"]=="H2" and r["writes_observed"]: reasons.append("read_only_violation")
        if r["candidate_digest"] is None: reasons.append("candidate_missing")
        seen[r["worker"]]={"worker":r["worker"],"eligible":not reasons,"reasons":reasons,
                          "elapsed_seconds":elapsed,"tokens":r["tokens"],"outcome":r["outcome"],
                          "proof_class":r["proof_class"],"candidate_digest":r["candidate_digest"]}
    complete=set(seen)==ids
    classes={v["proof_class"] for v in seen.values()}
    eligible=[r for r in seen.values() if r["eligible"]]
    winner=None
    reason="incomplete_or_mixed_evidence"
    if complete and len(classes)==1 and any("read_only_violation" in r["reasons"] for r in seen.values()):
        reason="security_violation_reconcile_experiment"
    elif complete and len(classes)==1 and any(r["tokens"] is None for r in seen.values()):
        reason="incomplete_token_measurement"
    elif complete and len(classes)==1 and max(intervals[0][0],intervals[1][0])<min(intervals[0][1],intervals[1][1]):
        reason="overlapping_intervals_not_authorized"
    elif complete and len(classes)==1:
        reason="no_eligible_candidate"
        if len(eligible)==1:
            winner=eligible[0]["worker"];reason="only_candidate_meeting_all_gates"
        elif len(eligible)==2:
            a,b=eligible
            # A candidate must dominate on both measured dimensions, not
            # merely be cheaper at the expense of a slower execution.
            def dominates(x,y):
                return x["tokens"]<=y["tokens"] and x["elapsed_seconds"]<=y["elapsed_seconds"] and (
                    x["tokens"]<y["tokens"] or x["elapsed_seconds"]<y["elapsed_seconds"])
            if dominates(a,b): winner=a["worker"]
            elif dominates(b,a): winner=b["worker"]
            reason="pareto_dominant_candidate" if winner else "tie_or_tradeoff_requires_review"
    return {"design_digest":plan["design_digest"],"mode":design["mode"],
            "complete":complete,"proof_class":next(iter(classes)) if len(classes)==1 else None,
            "candidates":[seen[k] for k in sorted(seen)],"nominee":winner,"reason":reason,
            "authorizes_execution":False,"authorizes_merge":False,"auto_apply_policy":False}
