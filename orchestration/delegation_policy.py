"""Research-informed delegation advice; never grants a claim or dispatch.

Prefer deterministic work, then one executor. Parallelism is a proposal only
for disjoint tasks with measured benefit and verified independent capacity.
Independent review remains a separate mandatory quality gate when required.
"""
import re
from itertools import combinations
from providers import norm_scope, scopes_overlap, provider_identity

FIELDS = {"id", "scope", "resources", "depends_on", "deterministic", "risk",
          "provider", "account_id", "capacity_verified"}
RISK = {"low", "medium", "high", "critical"}


def _text(v):
    return isinstance(v, str) and bool(v.strip()) and v == v.strip()


def _list(v):
    return isinstance(v, list) and all(_text(x) for x in v) and len(v) == len(set(v))


def advise(tasks, evidence=None):
    def out(strategy, reason, batches=(), reviews=()):
        return {"strategy": strategy, "reason": reason, "batches": list(batches),
                "independent_review": list(reviews), "authorizes_execution": False}
    try:
        if not isinstance(tasks, list) or not tasks:
            raise ValueError("empty tasks")
        rows = {}
        for t in tasks:
            if not isinstance(t, dict) or set(t) != FIELDS or not _text(t["id"]) or t["id"] in rows:
                raise ValueError("invalid task")
            if (not _list(t["scope"]) or not t["scope"] or not _list(t["resources"])
                    or not _list(t["depends_on"]) or t["risk"] not in RISK
                    or type(t["deterministic"]) is not bool or type(t["capacity_verified"]) is not bool):
                raise ValueError("invalid task properties")
            if any(norm_scope(s) != s or s.startswith("/") or s == ".." or s.startswith("../") for s in t["scope"]):
                raise ValueError("scope must be canonical")
            if not t["deterministic"] and (provider_identity(t["provider"]) not in ("claude", "codex")
                                          or not _text(t["account_id"])):
                raise ValueError("unknown provider/account")
            rows[t["id"]] = t
        pending = {k: set(t["depends_on"]) for k,t in rows.items()}
        if any(not deps <= rows.keys() for deps in pending.values()):
            raise ValueError("unknown dependency")
        layers = []
        while pending:
            ready = sorted(k for k,d in pending.items() if not d)
            if not ready:
                raise ValueError("cyclic graph")
            layers.append(ready)
            pending = {k:d-set(ready) for k,d in pending.items() if k not in ready}
        reviews = sorted(k for k,t in rows.items() if t["risk"] in ("high","critical"))
        # Require a local, comparable, reviewed experiment; literature alone
        # does not establish benefit for this project. Thresholds are policy
        # defaults, not reported scientific constants.
        supported = (isinstance(evidence, dict) and evidence.get("scope") == "matched_local_tasks"
                     and evidence.get("independently_reviewed") is True
                     and type(evidence.get("pairs")) is int and evidence["pairs"] >= 5
                     and evidence.get("quality_noninferior") is True
                     and evidence.get("median_cost_improved") is True
                     and evidence.get("median_time_improved") is True
                     and _text(evidence.get("proof_ref")))
        batches, parallel = [], False
        for layer in layers:
            deterministic = [k for k in layer if rows[k]["deterministic"]]
            candidates = [k for k in layer if not rows[k]["deterministic"]]
            batches.extend({"mode":"deterministic","tasks":[k]} for k in deterministic)
            def compatible(a,b):
                a,b=rows[a],rows[b]
                return (a["capacity_verified"] and b["capacity_verified"]
                        and a["risk"] == b["risk"] == "low"
                        and provider_identity(a["provider"]) != provider_identity(b["provider"])
                        and set(a["resources"]).isdisjoint(b["resources"])
                        and not any(scopes_overlap(x,y) for x in a["scope"] for y in b["scope"]))
            while candidates:
                first = candidates.pop(0)
                other = next((k for k in candidates if supported and compatible(first,k)),None)
                if other is not None:
                    candidates.remove(other)
                    batches.append({"mode":"parallel_candidate","tasks":[first,other]})
                    parallel = True
                else:
                    batches.append({"mode":"single_executor","tasks":[first]})
        strategy = "selective_parallel" if parallel else ("deterministic_only" if all(t["deterministic"] for t in tasks) else "serial")
        return out(strategy,"advisory_plan_requires_current_authority",batches,reviews)
    except (ValueError,TypeError,KeyError,AttributeError):
        return out("defer","invalid_or_unverified_task_graph")
