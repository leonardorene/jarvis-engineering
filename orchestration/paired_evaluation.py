"""Descriptive paired evaluation for Jarvis variants.

The design must be frozen before measurements. This function checks declared
records, not randomization, native provenance or independent review authenticity.
Missing/blocked/failed attempts remain in the denominator. No causal claim or
automatic policy promotion is made.
"""
from collections import Counter
from decimal import Decimal
from statistics import median
import re
from providers import _aware
from continuity_authority import digest

VARIANTS = ("baseline", "candidate")
OUTCOMES = {"accepted", "failed", "blocked", "timeout"}
METRICS = ("elapsed_seconds", "human_seconds", "native_tokens", "actual_usd",
           "interventions", "rework_count", "new_static_warnings")
DESIGN_FIELDS = {"experiment_id", "frozen_at", "variants", "pairs", "token_basis"}
PAIR_FIELDS = {"pair_id", "stratum", "task_fingerprint", "acceptance_digest",
               "environment_digest", "first"}
ROW_FIELDS = {"pair_id", "variant", "revision", "task_fingerprint",
              "acceptance_digest", "environment_digest", "started_at", "ended_at",
              "outcome", "metrics", "review_ref", "proof_class", "evidence_ref"}


def _text(v):
    return isinstance(v, str) and bool(v.strip()) and v == v.strip()


def _sha(v, lengths=(64,)):
    return isinstance(v, str) and len(v) in lengths and re.fullmatch(r"[0-9a-f]+", v) is not None


def _number(v, field):
    if v is None:
        return None
    if field == "actual_usd":
        if not isinstance(v, str) or not re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,8})?", v):
            raise ValueError("invalid decimal cost")
        return Decimal(v)
    if type(v) is not int or not 0 <= v <= 2**63 - 1:
        raise ValueError("invalid metric: " + field)
    return v


def _time(v):
    value = _aware(v)
    if value is None:
        raise ValueError("timezone-aware timestamp required")
    return value


def _index(rows, key):
    if not isinstance(rows, list):
        raise ValueError("expected list")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("expected object")
        k = key(row)
        if k in result:
            raise ValueError("duplicate observation or pair")
        result[k] = row
    return result


def compare(design, measurements):
    """Return descriptive results; no inference from synthetic or incomplete data."""
    if not isinstance(design, dict) or set(design) != DESIGN_FIELDS or not _text(design["experiment_id"]):
        raise ValueError("invalid design")
    frozen = _time(design["frozen_at"])
    revisions = design["variants"]
    if (not isinstance(revisions, dict) or set(revisions) != set(VARIANTS)
            or not all(_sha(v,(40,64)) for v in revisions.values())
            or len(set(revisions.values())) != 2):
        raise ValueError("two distinct pinned variants required")
    if not _text(design["token_basis"]):
        raise ValueError("declared comparable token accounting basis required")
    pairs = _index(design["pairs"], lambda r:r["pair_id"])
    if not pairs:
        raise ValueError("no preregistered pairs")
    for pair in pairs.values():
        if (set(pair) != PAIR_FIELDS or not _text(pair["pair_id"]) or not _text(pair["stratum"])
                or pair["first"] not in VARIANTS
                or not all(_sha(pair[k]) for k in ("task_fingerprint","acceptance_digest","environment_digest"))):
            raise ValueError("invalid pair design")
    if len({p["task_fingerprint"] for p in pairs.values()}) != len(pairs):
        raise ValueError("duplicate task fingerprint")
    rows = _index(measurements, lambda r:(r["pair_id"],r["variant"]))
    values = {}
    for (pid,variant), row in rows.items():
        if set(row) != ROW_FIELDS or pid not in pairs or variant not in VARIANTS:
            raise ValueError("unregistered observation")
        pair = pairs[pid]
        if row["revision"] != revisions[variant] or any(row[k] != pair[k] for k in
                ("task_fingerprint","acceptance_digest","environment_digest")):
            raise ValueError("measurement differs from frozen design")
        started,ended = _time(row["started_at"]),_time(row["ended_at"])
        if not frozen <= started <= ended:
            raise ValueError("measurement precedes registration or has invalid interval")
        if (row["outcome"] not in OUTCOMES or not _text(row["evidence_ref"])
                or row["proof_class"] not in ("native_observed","offline_fixture")):
            raise ValueError("invalid outcome evidence")
        if row["outcome"] == "accepted" and not _text(row["review_ref"]):
            raise ValueError("acceptance requires review reference")
        metrics = row["metrics"]
        if not isinstance(metrics,dict) or set(metrics) != set(METRICS):
            raise ValueError("complete metric schema required; use null for unknown")
        measured = {k:_number(metrics[k],k) for k in METRICS}
        if measured["elapsed_seconds"] is not None and measured["elapsed_seconds"] != int((ended-started).total_seconds()):
            raise ValueError("elapsed time inconsistent with interval")
        if (measured["human_seconds"] is not None and measured["elapsed_seconds"] is not None
                and measured["human_seconds"] > measured["elapsed_seconds"]):
            raise ValueError("human time exceeds elapsed interval")
        values[(pid,variant)] = measured
    complete = [pid for pid in pairs if all((pid,v) in rows for v in VARIANTS)]
    for pid in complete:
        first = pairs[pid]["first"]
        second = VARIANTS[1] if first == VARIANTS[0] else VARIANTS[0]
        if _time(rows[(pid,first)]["ended_at"]) > _time(rows[(pid,second)]["started_at"]):
            raise ValueError("paired order differs from design or intervals overlap")
        if rows[(pid,first)]["proof_class"] != rows[(pid,second)]["proof_class"]:
            raise ValueError("mixed proof classes within pair")
    classes = {r["proof_class"] for r in rows.values()}
    if len(classes)>1:
        raise ValueError("mixed native and fixture experiments")
    outcomes = {}
    for variant in VARIANTS:
        counts=Counter(r["outcome"] for (_,v),r in rows.items() if v==variant)
        outcomes[variant]={"planned":len(pairs),"observed":sum(counts.values()),
                           "missing":len(pairs)-sum(counts.values()),
                           **{k:counts[k] for k in sorted(OUTCOMES)}}
    delta = {}
    for field in METRICS:
        diffs = [values[(pid,"candidate")][field]-values[(pid,"baseline")][field] for pid in complete
                 if all(values[(pid,v)][field] is not None for v in VARIANTS)]
        med = median(diffs) if diffs else None
        delta[field]={"measured_pairs":len(diffs),"missing_pairs":len(pairs)-len(diffs),
                      "median_candidate_minus_baseline":str(med) if isinstance(med,Decimal) else med,
                      "candidate_lower":sum(v<0 for v in diffs),
                      "candidate_higher":sum(v>0 for v in diffs)}
    acceptance = Counter((rows[(pid,"baseline")]["outcome"]=="accepted",
                          rows[(pid,"candidate")]["outcome"]=="accepted") for pid in complete)
    return {"experiment_id":design["experiment_id"],"design_digest":digest(design),
            "planned_pairs":len(pairs),"complete_pairs":len(complete),
            "proof_class":next(iter(classes)) if classes else None,
            "outcomes":outcomes,"paired_deltas":delta,
            "acceptance_transitions":{"both_accepted":acceptance[(True,True)],
                "only_baseline":acceptance[(True,False)],"only_candidate":acceptance[(False,True)],
                "neither_accepted":acceptance[(False,False)]},
            "causal_effect_established":False,"auto_apply_policy":False,
            "limitations":["declared provenance and randomization not independently verified",
                           "descriptive matched pairs, not a causal estimate",
                           "token accounting must be comparable; shared quota is not a token metric"]}
