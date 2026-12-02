import copy
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from delegation_policy import advise
from evidence_handoff import prepare
from continuity_authority import artifact_digest

def task(id, **changes):
    return dict({"id":id,"scope":["repo/"+id],"resources":[id],"depends_on":[],
                 "deterministic":False,"risk":"low","provider":"codex","account_id":"a",
                 "capacity_verified":True},**changes)

EVIDENCE={"scope":"matched_local_tasks","independently_reviewed":True,"pairs":5,
          "quality_noninferior":True,"median_cost_improved":True,"median_time_improved":True,
          "proof_ref":"fixture:study"}

class DelegationTests(unittest.TestCase):
    def test_default_serial_without_local_evidence(self):
        r=advise([task("a"),task("b",provider="claude")])
        self.assertEqual(r["strategy"],"serial")
        self.assertFalse(r["authorizes_execution"])

    def test_parallel_requires_independent_provider_scope_and_resource(self):
        a,b=task("a"),task("b",provider="claude")
        self.assertEqual(advise([a,b],EVIDENCE)["strategy"],"selective_parallel")
        for change in ({"provider":"OpenAI Codex"},{"resources":["a"]},{"scope":["repo/a/sub"]},
                       {"capacity_verified":False},{"risk":"high"},{"depends_on":["a"]}):
            with self.subTest(change=change):
                self.assertEqual(advise([a,{**b,**change}],EVIDENCE)["strategy"],"serial")

    def test_deterministic_work_and_review_gate(self):
        r=advise([task("a",deterministic=True),task("b",risk="critical",depends_on=["a"])],EVIDENCE)
        self.assertEqual(r["batches"][0]["mode"],"deterministic")
        self.assertEqual(r["independent_review"],["b"])
        self.assertEqual(advise([task("a",deterministic=True)])["strategy"],"deterministic_only")

    def test_experiment_claims_must_be_complete(self):
        for change in ({"pairs":4},{"quality_noninferior":False},{"median_time_improved":False},
                       {"independently_reviewed":False},{"proof_ref":""}):
            self.assertEqual(advise([task("a"),task("b",provider="claude")],{**EVIDENCE,**change})["strategy"],"serial")

    def test_unknown_or_cyclic_graph_defers(self):
        for tasks in ([task("a",depends_on=["x"])],[task("a",depends_on=["a"])],
                      [task("a",provider="unknown")],[task("a"),task("a")]):
            self.assertEqual(advise(tasks)["strategy"],"defer")

class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/"result.json").write_text("fixture evidence")
        self.item={"mission_id":"mission","plan_digest":"a"*64,"claim_id":"b"*64,
                   "revision":"c"*40,"sender":"executor","recipient":"reviewer","status":"passed",
                   "criteria":{"C1":"PASS"},"artifacts":{"result.json":artifact_digest(self.root,"result.json")},
                   "blockers":[],"next_activity":"review"}
    def check(self,**changes):
        return prepare({**self.item,**changes},self.root,expected_mission="mission",expected_plan="a"*64,
                       expected_claim="b"*64,expected_revision="c"*40")
    def test_index_only_and_identity(self):
        r=self.check()
        self.assertEqual(r["status"],"INDEX_READY")
        self.assertFalse(r["authorizes_execution"])
        self.assertNotIn("fixture evidence",str(r))
        for change in ({"claim_id":"d"*64},{"revision":"d"*40},{"recipient":"executor"},{"mission_id":"other"}):
            self.assertEqual(self.check(**change)["status"],"BLOCKED")
    def test_incomplete_acceptance_and_drift(self):
        self.assertEqual(self.check(criteria={"C1":"NOT_RUN"})["status"],"BLOCKED")
        self.assertEqual(self.check(status="uncertain")["status"],"BLOCKED")
        (self.root/"result.json").write_text("changed")
        self.assertEqual(self.check()["status"],"BLOCKED")
    def test_oversize_and_unknown_fields(self):
        self.assertEqual(self.check(criteria={"C"+str(i):"PASS" for i in range(1000)})["status"],"BLOCKED")
        self.assertEqual(self.check(transcript="unbounded")["status"],"BLOCKED")
