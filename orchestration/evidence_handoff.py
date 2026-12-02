"""Compact evidence-bound handoff for agents. No free-form transcript injection.

References must resolve inside the trusted evidence root. The receiving agent
gets a bounded index, not the source contents. Integrity is not authenticity.
"""
import json
import re
from continuity_authority import verify_manifest, sha, ident, digest

MAX_BYTES = 8192
FIELDS = {"mission_id","plan_digest","claim_id","revision","sender","recipient",
          "status","criteria","artifacts","blockers","next_activity"}
STATUSES = {"paused","passed","failed","uncertain"}


def prepare(item, root, *, expected_mission, expected_plan, expected_claim, expected_revision):
    def deny(reason):
        return {"status":"BLOCKED","reason":reason,"authorizes_execution":False}
    try:
        if not isinstance(item,dict) or set(item)!=FIELDS:
            return deny("invalid_shape")
        if (item["mission_id"] != expected_mission or item["plan_digest"] != expected_plan
                or item["claim_id"] != expected_claim or item["revision"] != expected_revision
                or not sha(item["plan_digest"]) or not sha(item["claim_id"])):
            return deny("identity_mismatch")
        if not all(ident(item[k]) for k in ("mission_id","sender","recipient","next_activity")) or item["sender"] == item["recipient"]:
            return deny("invalid_roles_or_activity")
        if item["status"] not in STATUSES:
            return deny("invalid_status")
        criteria = item["criteria"]
        blockers = item["blockers"]
        if (not isinstance(criteria,dict) or not criteria
                or not all(isinstance(k,str) and re.fullmatch(r"(?:gate:)?[A-Za-z0-9._-]{1,128}",k) and v in ("PASS","FAIL","NOT_RUN","BLOCKED") for k,v in criteria.items())
                or not isinstance(blockers,list) or not all(ident(k) for k in blockers)
                or len(blockers)!=len(set(blockers))):
            return deny("invalid_criterion_or_blocker_index")
        if item["status"] == "passed" and (blockers or any(v!="PASS" for v in criteria.values())):
            return deny("incomplete_acceptance")
        if item["status"] in ("failed","uncertain") and not blockers:
            return deny("missing_blocker")
        encoded=json.dumps(item,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        if len(encoded)>MAX_BYTES:
            return deny("handoff_exceeds_byte_budget")
        verify_manifest(root,item["artifacts"])
        return {"status":"INDEX_READY","bytes":len(encoded),"digest":digest(item),
                "handoff":item,"authorizes_execution":False}
    except (ValueError,TypeError,KeyError,AttributeError,OSError,OverflowError):
        return deny("invalid_or_unverifiable_artifact")

def prepare_bound(item, root, *, plan, claim_id, revision, activity, expected_artifacts):
    """Strict S2/R1 handoff tied to immutable plan, named roles and criterion set.

    The controller, not an executor's summary, provides expected artifacts.
    This check does not authenticate provider identities or enforce process isolation.
    """
    blocked={"status":"BLOCKED","reason":"handoff_not_bound_to_assigned_review","authorizes_execution":False}
    try:
        roles=plan["roles"]
        if (not isinstance(roles,dict) or set(roles)!={"root","executor","reviewer"}
                or not all(ident(v) for v in roles.values()) or len(set(roles.values()))!=3):
            return blocked
        expected={r["criterion"] for r in plan["quality_requirements"][activity]}
        if (not isinstance(item,dict) or item.get("sender")!=roles["executor"]
                or item.get("recipient")!=roles["reviewer"] or item.get("next_activity")!="review"
                or item.get("status")!="passed" or not isinstance(item.get("criteria"),dict)
                or set(item["criteria"])!=expected or item.get("artifacts")!=expected_artifacts):
            return blocked
        return prepare(item,root,expected_mission=plan["mission_id"],expected_plan=digest(plan),
                       expected_claim=claim_id,expected_revision=revision)
    except (ValueError,TypeError,KeyError,AttributeError):
        return blocked
