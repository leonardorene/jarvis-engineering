import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from continuity_authority import artifact_digest
from strategy_experiments import freeze, adjudicate


class StrategyExperimentsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.design={"experiment_id":"exp","mode":"B2","task_digest":"a"*64,"revision":"b"*40,
                     "suite_digest":"c"*64,"environment_digest":"d"*64,"frozen_at":"2026-12-01T10:00:00Z",
                     "criteria":["positive","negative"],"reviewer":"review","token_basis":"inclusive-native-total-v1",
                     "limits":{"tokens":1000,"elapsed_seconds":300},
                     "workers":[{"id":i,"provider":p,"account_id":"account","model":"model","reasoning":"medium",
                                 "workspace":"/fixture/"+i} for i,p in (("a","codex"),("b","claude"))]}
    def artifact(self,name):
        (self.root/name).write_text(name)
        return {name:artifact_digest(self.root,name)}
    def row(self,worker,**kw):
        candidate=self.artifact(worker+".txt")
        return dict({"worker":worker,"design_digest":freeze(self.design)["design_digest"],
                     "revision":self.design["revision"],"suite_digest":self.design["suite_digest"],
                     "environment_digest":self.design["environment_digest"],
                     "started_at":"2026-12-01T10:01:00Z" if worker=="a" else "2026-12-01T10:04:00Z",
                     "ended_at":"2026-12-01T10:02:00Z" if worker=="a" else "2026-12-01T10:05:00Z",
                     "worker_config":next(w for w in self.design["workers"] if w["id"]==worker),
                     "token_basis":self.design["token_basis"],
                     "outcome":"accepted","tokens":500,"criteria":{"positive":"PASS","negative":"PASS"},
                     "manifest":candidate,"reviewer":"review","review_verdict":"PASS",
                     "review_manifest":self.artifact(worker+"-review.txt"),"writes_observed":True,
                     "proof_class":"offline_fixture","candidate_digest":next(iter(candidate.values()))},**kw)
    def compare(self,*rows):
        result=adjudicate(self.design,list(rows),self.root)
        self.assertFalse(result["authorizes_execution"])
        self.assertFalse(result["authorizes_merge"])
        self.assertFalse(result["auto_apply_policy"])
        return result
    def test_frozen_budget_and_serial_default(self):
        result=freeze(self.design)
        self.assertEqual(result["maximum_candidate_tokens"],2000)
        self.assertEqual(result["execution"],"serial_only_until_native_admission")
        self.assertFalse(result["authorizes_execution"])
    def test_shared_worktree_or_self_review_rejected(self):
        self.design["workers"][1]["workspace"]="/FIXTURE/a/child"
        with self.assertRaises(ValueError): freeze(self.design)
        self.design["workers"][1]["workspace"]="/fixture/b"
        self.design["reviewer"]="a"
        with self.assertRaises(ValueError): freeze(self.design)
    def test_winner_must_pass_frozen_criteria(self):
        result=self.compare(self.row("a",tokens=10,criteria={"positive":"PASS","negative":"FAIL"}),self.row("b"))
        self.assertEqual(result["nominee"],"b")
    def test_pareto_and_tie(self):
        self.assertEqual(self.compare(self.row("a",tokens=400),self.row("b"))["nominee"],"a")
        self.assertIsNone(self.compare(self.row("a"),self.row("b"))["nominee"])
        self.assertIsNone(self.compare(self.row("a",tokens=400,ended_at="2026-12-01T10:03:00Z"),self.row("b"))["nominee"])
    def test_hypothesis_read_only(self):
        self.design["mode"]="H2"
        result=self.compare(self.row("a"),self.row("b",writes_observed=False))
        self.assertIsNone(result["nominee"])
        self.assertEqual(result["reason"],"security_violation_reconcile_experiment")
        self.assertEqual(self.compare(self.row("a",outcome="failed",writes_observed=False),self.row("b",writes_observed=False))["nominee"],"b")
    def test_missing_mixed_or_overbudget_results(self):
        self.assertIsNone(self.compare(self.row("a"))["nominee"])
        self.assertIsNone(self.compare(self.row("a"),self.row("b",proof_class="native_observed"))["nominee"])
        self.assertIsNone(self.compare(self.row("a",tokens=None),self.row("b",tokens=1001))["nominee"])
    def test_unknown_token_or_overlapping_execution_blocks_nomination(self):
        self.assertIsNone(self.compare(self.row("a",tokens=None),self.row("b"))["nominee"])
        result=self.compare(self.row("a"),self.row("b",started_at="2026-12-01T10:01:30Z"))
        self.assertEqual(result["reason"],"overlapping_intervals_not_authorized")
        self.assertIsNone(result["nominee"])
    def test_worker_or_accounting_drift(self):
        row=self.row("a")
        row["worker_config"]={**row["worker_config"],"model":"different"}
        with self.assertRaises(ValueError): self.compare(row)
        with self.assertRaises(ValueError): self.compare(self.row("a",token_basis="other"))
    def test_failed_and_blocked_remain_in_denominator(self):
        result=self.compare(self.row("a",outcome="failed"),self.row("b",outcome="blocked"))
        self.assertEqual(len(result["candidates"]),2)
        self.assertIsNone(result["nominee"])
    def test_no_result_can_change_frozen_tests(self):
        with self.assertRaises(ValueError): self.compare(self.row("a",suite_digest="e"*64))
    def test_candidate_and_review_integrity(self):
        row=self.row("a")
        (self.root/"a.txt").write_text("drift")
        with self.assertRaises(ValueError): self.compare(row)
        row=self.row("a")
        row["review_manifest"]=row["manifest"]
        with self.assertRaises(ValueError): self.compare(row)
    def test_invalid_budget_and_duplicate_candidates(self):
        self.design["limits"]["tokens"]=True
        with self.assertRaises(ValueError): freeze(self.design)
        self.design["limits"]["tokens"]=1000
        with self.assertRaises(ValueError): self.compare(self.row("a"),self.row("a"))
