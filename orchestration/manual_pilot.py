"""Manual pilot evidence ledger, separate from synthetic EC and native authority.

The trusted operator supplies reported receipts, not authenticated provider
events. This module launches nothing, does not admit work or mark an SPT done.
Use a dedicated private journal and evidence directory per pilot.
"""
from datetime import datetime, timezone
from pathlib import Path
import stat
import re

from continuity_authority import digest, ident, graph, sha, verify_manifest
from continuity_journal import ContinuityJournal, JournalError
from providers import _aware

FIELDS={"pilot_id","plan","repository","base_revision","checkout_id","generation",
        "scope","owner","environment","baseline_manifest"}
GATES={"owner_authorization","scope_and_ownership","resource_and_containment",
       "quota_and_spend","quality_plan"}
STEPS=("freeze","executor_start","executor_result","reviewer_start","reviewer_result","close")
KINDS={"manual:"+step for step in STEPS}
REV=re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _private(path):
    p=Path(path)
    st=p.lstat()
    import os
    if (not p.is_absolute() or p.resolve()!=p or not stat.S_ISDIR(st.st_mode)
            or st.st_uid!=os.geteuid() or st.st_mode&0o077):
        raise ValueError("private canonical owned directory required")
    return p


def _valid_design(design):
    if not isinstance(design,dict) or set(design)!=FIELDS:
        raise ValueError("invalid pilot design")
    graph(design["plan"])
    if (not ident(design["pilot_id"]) or not ident(design["checkout_id"])
            or not ident(design["owner"]) or type(design["generation"]) is not int
            or design["generation"]<1 or not isinstance(design["repository"],str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",design["repository"])
            or not isinstance(design["base_revision"],str) or not REV.fullmatch(design["base_revision"])
            or design["scope"]!=design["plan"]["mission_scope"]
            or design["environment"]!=design["plan"]["environment"]
            or "roles" not in design["plan"]
            or design["plan"]["mission_id"].casefold()=="spt-95"):
        raise ValueError("pilot design binding invalid")


def _out(status, reason, **extra):
    return {"status":status,"reason":reason,"source":"operator_reported",
            "authorizes_execution":False,"native_verified":False,
            "acceptance_verified":False,"changes_spt_state":False,**extra}


def _history(events, design):
    """Dedicated ledger: reject foreign events and unexpected stage ordering."""
    history=[]
    for event in events[1:]:
        p=event["payload"]
        if (event["kind"] not in KINDS or p.get("pilot_digest")!=digest(design)
                or len(history)>=len(STEPS)
                or event["kind"]!="manual:"+STEPS[len(history)]):
            raise ValueError("foreign or invalid pilot history")
        if history and history[-1]["receipt"].get("outcome") in ("failed","uncertain","rejected"):
            raise ValueError("history continued after blocking outcome")
        history.append(p)
    return history


def record(journal, evidence_root, design, stage, receipt, *, now=None):
    """CAS via transact; immutable design, serial external receipts, no auto retry.

    All gate reports are operator assertions with verified artifact bytes, not
    native proof. A failed/uncertain outcome stops the chain permanently.
    """
    try:
        now=datetime.now(timezone.utc) if now is None else now
        _valid_design(design)
        if stage not in STEPS or not isinstance(receipt,dict):
            raise ValueError("invalid stage")
        _private(journal.directory)
        root=_private(evidence_root)
        if root==journal.directory.resolve():
            raise ValueError("separate evidence root required")
        common={"actor","observed_at","manifest"}
        expected=common|({"gates"} if stage.endswith("_start") else
                         {"outcome","revision","criteria"} if stage.endswith("_result") else
                         {"outcome","revision"} if stage=="close" else set())
        if set(receipt)!=expected:
            raise ValueError("invalid receipt fields")
        roles=design["plan"]["roles"]
        actor=roles["executor"] if stage=="executor_result" else roles["reviewer"] if stage=="reviewer_result" else design["owner"]
        if receipt["actor"]!=actor:
            raise ValueError("wrong receipt actor")
        observed=_aware(receipt["observed_at"])
        if observed is None or observed>now:
            raise ValueError("invalid observation time")
        if stage.endswith("_start"):
            if (now-observed).total_seconds()>900 or not isinstance(receipt["gates"],dict) or set(receipt["gates"])!=GATES:
                raise ValueError("missing or stale operator gate reports")
            if any(v!="reported_pass" for v in receipt["gates"].values()):
                raise ValueError("operator gate not reported passed")
        if stage.endswith("_result") or stage=="close":
            allowed={"passed","failed","uncertain"} if stage!="close" else {"reported_accepted","rejected","uncertain"}
            if receipt["outcome"] not in allowed or not isinstance(receipt["revision"],str) or not REV.fullmatch(receipt["revision"]):
                raise ValueError("invalid outcome or revision")
            if stage.endswith("_result"):
                expected_criteria={f"{a}:{r['criterion']}" for a,rows in design["plan"]["quality_requirements"].items() for r in rows}
                criteria=receipt["criteria"]
                if (not isinstance(criteria,dict) or set(criteria)!=expected_criteria
                        or any(v not in ("passed","failed","unknown") for v in criteria.values())
                        or receipt["outcome"]=="passed" and any(v!="passed" for v in criteria.values())):
                    raise ValueError("criterion receipt incomplete")
        payload={"pilot_digest":digest(design),"stage":stage,"receipt":receipt}
        key="manual:"+digest([design["pilot_id"],stage])
        def decide(events):
            history=_history(events,design)
            old=next((e for e in events if e["event_id"]==key),None)
            if old:
                if old["payload"]!=payload or old["kind"]!="manual:"+stage:
                    return _out("BLOCKED","conflicting_receipt"),None
                return _out("RECORDED","historical_receipt_only",replayed=True),None
            if len(history)>=len(STEPS) or STEPS[len(history)]!=stage:
                return _out("BLOCKED","out_of_order_or_duplicate_stage"),None
            if history:
                prior=history[-1]["receipt"]
                if prior.get("outcome") in ("failed","uncertain","rejected"):
                    return _out("BLOCKED","prior_outcome_blocks"),None
                if _aware(prior["observed_at"])>observed:
                    return _out("BLOCKED","nonmonotonic_receipt_time"),None
            verify_manifest(root,design["baseline_manifest"])
            # Recheck earlier bytes, not only the newest receipt.
            for p in history:
                verify_manifest(root,p["receipt"]["manifest"])
            verify_manifest(root,receipt["manifest"])
            if stage in ("reviewer_result","close") and receipt["revision"]!=history[2]["receipt"]["revision"]:
                return _out("BLOCKED","review_revision_mismatch"),None
            return _out("RECORDED","operator_receipt_only",replayed=False),(key,"manual:"+stage,payload)
        return journal.transact(decide)
    except (ValueError,TypeError,KeyError,AttributeError,OSError,JournalError,OverflowError):
        return _out("BLOCKED","invalid_or_unverifiable_manual_receipt")


def status(journal, design, evidence_root):
    try:
        _valid_design(design)
        _private(journal.directory)
        root=_private(evidence_root)
        history=_history(journal.read(),design)
        verify_manifest(root,design["baseline_manifest"])
        for p in history:
            verify_manifest(root,p["receipt"]["manifest"])
        terminal=bool(history and history[-1]["receipt"].get("outcome") in ("failed","uncertain","rejected"))
        next_stage=None if terminal or len(history)==len(STEPS) else STEPS[len(history)]
        return _out("OBSERVED","reported_lifecycle_only",stages=[p["stage"] for p in history],
                    next_receipt=next_stage,reported_outcome=history[-1]["receipt"].get("outcome") if history else None)
    except (ValueError,TypeError,KeyError,AttributeError,OSError,JournalError,OverflowError):
        return _out("BLOCKED","invalid_or_unverifiable_manual_history")
