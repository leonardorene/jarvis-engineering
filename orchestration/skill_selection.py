"""Selective, version-pinned skills index. Never injects instructions or grants tools.

Mandatory safety skills remain mandatory. Optional skills need task relevance,
compatible runtime, actual bytes and comparable reviewed local evidence.
Controller trust and native skill loading are separate gates.
"""
from continuity_authority import artifact_digest, digest
import re

FIELDS={"id","version","path","sha256","capabilities","providers","mandatory","estimated_tokens"}
TASK={"capabilities","mandatory_ids","provider","token_budget"}
EVIDENCE={"skill_id","version","sha256","provider","capabilities","pairs","quality_noninferior",
          "median_tokens_saved","independently_reviewed","proof_manifest"}


def _text(v):
    return isinstance(v,str) and bool(v) and v==v.strip()


def _list(v):
    return isinstance(v,list) and all(_text(x) for x in v) and len(v)==len(set(v))


def _int(v):
    return type(v) is int and 0<=v<=2**31-1


def select(task, registry, experiments, root):
    def out(status,reason,selected=(),skipped=()):
        return {"status":status,"reason":reason,"selected":list(selected),"skipped":list(skipped),
                "authorizes_execution":False,"injects_context":False,"auto_apply_policy":False}
    try:
        from providers import provider_identity
        from continuity_authority import verify_manifest
        if (not isinstance(task,dict) or set(task)!=TASK or not _list(task["capabilities"])
                or not _list(task["mandatory_ids"]) or not _int(task["token_budget"])
                or provider_identity(task["provider"]) not in ("codex","claude")):
            return out("BLOCKED","invalid_task")
        provider=provider_identity(task["provider"])
        if not isinstance(registry,list) or not isinstance(experiments,list):
            return out("BLOCKED","invalid_registry")
        entries={}
        for row in registry:
            if (not isinstance(row,dict) or set(row)!=FIELDS
                    or not all(_text(row[k]) for k in ("id","version","path","sha256"))
                    or not re.fullmatch(r"[0-9a-f]{64}",row["sha256"])
                    or not _list(row["capabilities"]) or not _list(row["providers"])
                    or not set(row["providers"])<= {"codex","claude"}
                    or type(row["mandatory"]) is not bool or not _int(row["estimated_tokens"])
                    or row["estimated_tokens"]==0 or row["id"] in entries):
                return out("BLOCKED","invalid_or_duplicate_skill")
            entries[row["id"]]=row
        required=set(task["mandatory_ids"]) | {k for k,r in entries.items() if r["mandatory"]}
        if not required<=entries.keys():
            return out("BLOCKED","mandatory_skill_missing")
        indexed={}
        for e in experiments:
            if not isinstance(e,dict) or set(e)!=EVIDENCE or not _text(e["skill_id"]) or e["skill_id"] in indexed:
                return out("BLOCKED","invalid_or_duplicate_experiment")
            indexed[e["skill_id"]]=e
        selected,skipped=[],[]
        remaining=task["token_budget"]
        caps=set(task["capabilities"])
        def verified(row):
            try:
                return artifact_digest(root,row["path"])==row["sha256"]
            except (OSError,ValueError,TypeError):
                return False
        def index(row):
            return {k:row[k] for k in ("id","version","path","sha256","estimated_tokens")}
        for key in sorted(required):
            row=entries[key]
            if provider not in row["providers"] or not verified(row):
                return out("BLOCKED","mandatory_skill_unavailable:"+key)
            if row["estimated_tokens"]>remaining:
                return out("BLOCKED","mandatory_context_exceeds_budget")
            selected.append(index(row))
            remaining-=row["estimated_tokens"]
        optional=[]
        for key,row in sorted(entries.items()):
            if key in required: continue
            reason=None
            relevant=set(row["capabilities"]) & caps
            if not relevant: reason="not_relevant"
            elif provider not in row["providers"]: reason="provider_incompatible"
            elif not verified(row): reason="artifact_unverified"
            else:
                e=indexed.get(key,{})
                if (e.get("version")!=row["version"] or e.get("sha256")!=row["sha256"] or e.get("provider")!=provider
                        or not _list(e.get("capabilities")) or not relevant<=set(e["capabilities"])
                        or not _int(e.get("pairs")) or e["pairs"]<5
                        or e.get("quality_noninferior") is not True or e.get("independently_reviewed") is not True
                        or not _int(e.get("median_tokens_saved")) or e["median_tokens_saved"]<=row["estimated_tokens"]):
                    reason="local_benefit_unverified"
                else:
                    try:
                        verify_manifest(root,e["proof_manifest"])
                    except (OSError,ValueError,TypeError,KeyError):
                        reason="evaluation_artifact_unverified"
            if reason: skipped.append({"id":key,"reason":reason})
            else: optional.append((e["median_tokens_saved"]-row["estimated_tokens"],key,row))
        for _,key,row in sorted(optional,key=lambda x:(-x[0],x[1])):
            if row["estimated_tokens"]>remaining:
                skipped.append({"id":key,"reason":"context_budget"});continue
            selected.append(index(row));remaining-=row["estimated_tokens"]
        return {**out("INDEX_READY","bounded_reviewed_skill_references",selected,skipped),
                "estimated_tokens":task["token_budget"]-remaining,
                "remaining_estimated_tokens":remaining,"selection_digest":digest(selected)}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return out("BLOCKED","invalid_or_unverifiable_input")
