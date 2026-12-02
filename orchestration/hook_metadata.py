"""Pure metadata projection for disposable hook captures.

A turn/prompt groups observations; it is NOT a unique native occurrence.
The caller must not use this result as an event_key, claim or journal write.
"""
import hashlib
import hmac
import json

PHASES={"SessionStart","Stop","SessionEnd"}
MAX_ID=512


def project_metadata(provider, payload, secret):
    out={"status":"BLOCKED","provider":None,"phase":None,"session_digest":None,
         "turn_group_digest":None,"stop_hook_active":None,"occurrence_verified":False,
         "authorizes_execution":False,"journal_write_allowed":False}
    if (provider not in ("claude","codex") or not isinstance(payload,dict)
            or not isinstance(secret,bytes) or len(secret)<32):
        return out
    out["provider"]=provider
    phase=payload.get("hook_event_name")
    if phase not in PHASES:
        return out
    out["phase"]=phase
    def pseudonym(domain,value):
        if not isinstance(value,str) or not value.strip() or len(value)>MAX_ID:
            return None
        return hmac.new(secret,json.dumps([provider,domain,value],ensure_ascii=True).encode(),
                        hashlib.sha256).hexdigest()
    session=pseudonym("session",payload.get("session_id"))
    if session is None:
        return out
    out["session_digest"]=session
    turn_field="prompt_id" if provider=="claude" else "turn_id"
    turn=pseudonym("turn",payload.get(turn_field))
    if turn is not None:
        out["turn_group_digest"]=pseudonym("group",session+":"+turn+":"+phase)
    flag=payload.get("stop_hook_active")
    out["stop_hook_active"]=flag if type(flag) is bool else None
    out["status"]="GROUP_ONLY" if turn is not None else "SESSION_ONLY"
    return out
