import hashlib
import tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta
import unittest
from copy import deepcopy

from continuity_journal import ContinuityJournal
import manual_pilot as m


class ManualPilotTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.evidence=root/"evidence";self.evidence.mkdir(mode=0o700)
        jd=root/"journal";jd.mkdir(mode=0o700)
        self.journal=ContinuityJournal(jd);self.journal.initialize()
        self.now=datetime.now(timezone.utc)
        self.manifest=self.artifact("baseline")
        md="sha256:"+"a"*64
        self.design={"pilot_id":"pilot-1","repository":"owner/repo","base_revision":"a"*40,
                     "checkout_id":"isolated-1","generation":1,"scope":["test"],"owner":"operator",
                     "environment":"fixture-env","baseline_manifest":self.manifest,
                     "plan":{"mission_id":"SPT-65","mission_digest":md,
                             "activities":[{"id":"work","depends_on":[]}],
                             "budget_cap_pp":{"five_hour":5,"weekly":5},
                             "resource_requirements":{"mission_digest":md},
                             "quality_requirements":{"work":[{"criterion":"ac-1","tests":["route"],
                                                               "invariant":"route","mutation_required":True}]},
                             "environment":"fixture-env","mission_scope":["test"],
                             "roles":{"root":"root","executor":"executor","reviewer":"reviewer"}}}

    def artifact(self,name):
        raw=name.encode()
        (self.evidence/name).write_bytes(raw)
        return {name:hashlib.sha256(raw).hexdigest()}

    def receipt(self,stage,**kw):
        actor={"executor_result":"executor","reviewer_result":"reviewer"}.get(stage,"operator")
        r={"actor":actor,"observed_at":self.now.isoformat(),"manifest":self.artifact(stage)}
        if stage.endswith("_start"):r["gates"]={k:"reported_pass" for k in m.GATES}
        if stage.endswith("_result"):r.update(outcome="passed",revision="b"*40,criteria={"work:ac-1":"passed"})
        if stage=="close":r.update(outcome="reported_accepted",revision="b"*40)
        r.update(kw)
        return r

    def record(self,stage,receipt=None):
        return m.record(self.journal,self.evidence,self.design,stage,
                        self.receipt(stage) if receipt is None else receipt,now=self.now)

    def advance(self,steps):
        for stage in steps:
            self.assertEqual(self.record(stage)["status"],"RECORDED",stage)

    def test_serial_receipts_are_not_native_or_acceptance_authority(self):
        self.advance(m.STEPS)
        out=m.status(self.journal,self.design,self.evidence)
        self.assertEqual(out["reported_outcome"],"reported_accepted")
        self.assertIsNone(out["next_receipt"])
        for key in ("authorizes_execution","native_verified","acceptance_verified","changes_spt_state"):
            self.assertFalse(out[key])

    def test_out_of_order_and_conflicting_replay(self):
        self.assertEqual(self.record("executor_start")["status"],"BLOCKED")
        receipt=self.receipt("freeze")
        self.assertEqual(self.record("freeze",receipt)["status"],"RECORDED")
        self.assertTrue(self.record("freeze",receipt)["replayed"])
        self.assertEqual(self.record("freeze",dict(receipt,actor="other"))["status"],"BLOCKED")
        self.assertEqual(len(self.journal.read()),2)

    def test_unknown_gate_and_stale_start(self):
        self.advance(["freeze"])
        r=self.receipt("executor_start");r["gates"]["quota_and_spend"]="unknown"
        self.assertEqual(self.record("executor_start",r)["status"],"BLOCKED")
        r=self.receipt("executor_start",observed_at=(self.now-timedelta(seconds=901)).isoformat())
        self.assertEqual(self.record("executor_start",r)["status"],"BLOCKED")

    def test_uncertain_result_stops_no_retry(self):
        self.advance(m.STEPS[:2])
        self.assertEqual(self.record("executor_result",self.receipt("executor_result",outcome="uncertain"))["status"],"RECORDED")
        self.assertEqual(self.record("reviewer_start")["status"],"BLOCKED")
        self.assertIsNone(m.status(self.journal,self.design,self.evidence)["next_receipt"])

    def test_review_revision_and_actor_bound(self):
        self.advance(m.STEPS[:4])
        self.assertEqual(self.record("reviewer_result",self.receipt("reviewer_result",actor="executor"))["status"],"BLOCKED")
        self.assertEqual(self.record("reviewer_result",self.receipt("reviewer_result",revision="c"*40))["status"],"BLOCKED")
        self.assertEqual(self.record("reviewer_result")["status"],"RECORDED")

    def test_artifact_tampering_and_design_drift(self):
        self.advance(["freeze"])
        (self.evidence/"freeze").write_text("tampered")
        self.assertEqual(self.record("executor_start")["status"],"BLOCKED")
        self.assertEqual(m.status(self.journal,self.design,self.evidence)["status"],"BLOCKED")
        (self.evidence/"freeze").write_text("freeze")
        self.design["generation"]=2
        self.assertEqual(self.record("executor_start")["status"],"BLOCKED")

    def test_missing_criteria_and_forbidden_spt(self):
        self.advance(m.STEPS[:2])
        self.assertEqual(self.record("executor_result",self.receipt("executor_result",criteria={}))["status"],"BLOCKED")
        self.design["plan"]["mission_id"]="SPT-95"
        self.assertEqual(self.record("executor_result")["status"],"BLOCKED")
