"""Fixture-only controller ingress for hook observations; never an EC transition.

A future trusted native controller must establish session/claim binding and a
stable event occurrence key. Existing hooks do not supply those guarantees.
No raw message, cwd, session token or hook transcript is written to the journal.
"""
from datetime import datetime, timezone
from continuity_authority import digest, project, sha, ident, verify_manifest
from continuity_journal import JournalError
import providers

BINDING={"mission_id","plan_digest","activity","claim_id","attempt","round",
         "identity_digest","start_digest","provider","session_digest","manifest"}
EVENT={"source","event_key","session_digest","provider","phase","observed_at"}
PHASES={"SessionStart","Stop","SessionEnd"}
KIND="hook.observed"


def observe(journal, plan, binding, event, evidence_root, now=None):
    def out(status,reason,**kw):
        return {"status":status,"reason":reason,"authorizes_execution":False,
                "changes_mission_state":False,"native_verified":False,**kw}
    try:
        now=datetime.now(timezone.utc) if now is None else now
        if not isinstance(now,datetime) or now.tzinfo is None or now.utcoffset() is None:
            return out("BLOCKED","invalid_clock")
        if (not isinstance(binding,dict) or set(binding)!=BINDING
                or not isinstance(event,dict) or set(event)!=EVENT
                or event["source"]!="trusted_offline_fixture"
                or event["phase"] not in PHASES or not sha(event["event_key"])
                or not all(sha(binding[k]) for k in ("plan_digest","claim_id","identity_digest","start_digest","session_digest"))
                or not ident(binding["activity"]) or type(binding["attempt"]) is not int
                or type(binding["round"]) is not int
                or binding["provider"] not in ("codex","claude")
                or event["provider"]!=binding["provider"]
                or event["session_digest"]!=binding["session_digest"]
                or binding["mission_id"]!=plan["mission_id"] or binding["plan_digest"]!=digest(plan)):
            return out("BLOCKED","invalid_or_unbound_hook_observation")
        checked=providers._aware(event["observed_at"])
        if checked is None or not 0<=(now-checked).total_seconds()<=900:
            return out("BLOCKED","observation_stale")
        # Identity key is globally scoped to the provider/session occurrence,
        # not the claimed activity. Rebinding the same occurrence conflicts.
        key="hook:observed:"+digest([event["provider"],event["session_digest"],event["event_key"]])
        payload={"binding":binding,"event":event}
        def decide(events):
            state=project(events,plan)
            old=next((r for r in events if r["event_id"]==key),None)
            if old:
                if old["kind"]!=KIND or old["payload"]!=payload:
                    return out("BLOCKED","hook_occurrence_identity_conflict"),None
                return out("RECORDED","identical_observation_already_recorded",replayed=True),None
            active=state["activities"].get(binding["activity"],{})
            claim=active.get("claim") or {}
            identity=state.get("identity") or {}
            if (state["stopped"] or binding["activity"] in state["invalidated"]
                    or active.get("state") not in ("running","paused","uncertain")
                    or claim.get("claim_id")!=binding["claim_id"]
                    or claim.get("attempt")!=binding["attempt"]
                    or claim.get("round")!=binding["round"]
                    or active.get("last_start")!=binding["start_digest"]
                    or digest(identity)!=binding["identity_digest"]
                    or identity.get("provider")!=binding["provider"]):
                return out("BLOCKED","no_matching_current_claim"),None
            verify_manifest(evidence_root,binding["manifest"])
            return out("RECORDED","fixture_observation_only",replayed=False),(key,KIND,payload)
        return journal.transact(decide)
    except (ValueError,TypeError,KeyError,AttributeError,OSError,JournalError,OverflowError):
        return out("BLOCKED","invalid_or_unverifiable_hook_evidence")
