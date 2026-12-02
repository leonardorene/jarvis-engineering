import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from paired_evaluation import compare, METRICS

def design():
    return {"experiment_id":"pilot","frozen_at":"2026-12-01T00:00:00Z",
            "variants":{"baseline":"a"*40,"candidate":"b"*40},"token_basis":"same-model-inclusive-v1",
            "pairs":[{"pair_id":"p1","stratum":"bugfix","task_fingerprint":"c"*64,
                      "acceptance_digest":"d"*64,"environment_digest":"e"*64,"first":"baseline"},
                     {"pair_id":"p2","stratum":"bugfix","task_fingerprint":"f"*64,
                      "acceptance_digest":"d"*64,"environment_digest":"e"*64,"first":"candidate"}]}

def row(pid,variant,**kw):
    d=design()
    pair=next(p for p in d["pairs"] if p["pair_id"]==pid)
    first=pair["first"]==variant
    return dict({"pair_id":pid,"variant":variant,"revision":d["variants"][variant],
                 **{k:pair[k] for k in ("task_fingerprint","acceptance_digest","environment_digest")},
                 "started_at":"2026-12-01T01:00:00Z" if first else "2026-12-01T02:00:00Z",
                 "ended_at":"2026-12-01T01:10:00Z" if first else "2026-12-01T02:10:00Z",
                 "outcome":"accepted","metrics":{**dict.fromkeys(METRICS),"elapsed_seconds":600},
                 "review_ref":"fixture:review","proof_class":"offline_fixture","evidence_ref":"fixture:run"},**kw)

class PairedEvaluationTests(unittest.TestCase):
    def test_missing_and_failed_attempts_remain_in_denominator(self):
        r=compare(design(),[row("p1","baseline"),row("p1","candidate",outcome="failed")])
        self.assertEqual(r["outcomes"]["candidate"]["planned"],2)
        self.assertEqual(r["outcomes"]["candidate"]["missing"],1)
        self.assertEqual(r["acceptance_transitions"]["only_baseline"],1)
        self.assertFalse(r["auto_apply_policy"])
        self.assertFalse(r["causal_effect_established"])
        self.assertIsNone(r["paired_deltas"]["actual_usd"]["median_candidate_minus_baseline"])

    def test_paired_cost_and_token_deltas_without_unknown_as_zero(self):
        a,b=row("p1","baseline"),row("p1","candidate")
        a["metrics"].update(native_tokens=100,actual_usd="0.20")
        b["metrics"].update(native_tokens=75,actual_usd="0.10")
        result=compare(design(),[a,b,row("p2","candidate")])
        self.assertEqual(result["paired_deltas"]["native_tokens"]["median_candidate_minus_baseline"],-25)
        self.assertEqual(result["paired_deltas"]["actual_usd"]["median_candidate_minus_baseline"],"-0.10")
        self.assertEqual(result["paired_deltas"]["native_tokens"]["missing_pairs"],1)

    def test_pinned_identity_and_duplicate_observations(self):
        r=row("p1","baseline")
        for change in ({"revision":"f"*40},{"acceptance_digest":"a"*64},{"environment_digest":"a"*64},
                       {"review_ref":None},{"started_at":"2026-11-30T00:00:00Z"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                compare(design(),[{**r,**change}])
        with self.assertRaises(ValueError):
            compare(design(),[r,r])

    def test_order_and_proof_class_mismatch(self):
        a,b=row("p1","baseline"),row("p1","candidate")
        with self.assertRaises(ValueError):
            compare(design(),[a,{**b,"proof_class":"native_observed"}])
        with self.assertRaises(ValueError):
            compare(design(),[a,{**b,"started_at":a["started_at"],"ended_at":a["ended_at"]}])

    def test_invalid_metrics_cannot_pass(self):
        for field,value in (("native_tokens",True),("actual_usd","NaN"),("elapsed_seconds",599),("human_seconds",601)):
            r=row("p1","baseline")
            r["metrics"][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                compare(design(),[r])
