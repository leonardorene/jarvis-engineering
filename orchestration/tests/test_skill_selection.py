from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from continuity_authority import artifact_digest
from skill_selection import select

class SkillSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.task={"capabilities":["backend"],"mandatory_ids":["safety"],"provider":"codex","token_budget":300}
        self.registry=[self.skill("safety",mandatory=True),self.skill("backend"),self.skill("mobile",capabilities=["mobile"])]
        (self.root/"proof.json").write_text("reviewed fixture")
        self.evidence=[{"skill_id":"backend","version":"1","sha256":self.registry[1]["sha256"],
                        "provider":"codex","capabilities":["backend"],"pairs":5,"quality_noninferior":True,
                        "median_tokens_saved":500,"independently_reviewed":True,
                        "proof_manifest":{"proof.json":artifact_digest(self.root,"proof.json")}}]
    def skill(self,id,**kw):
        p=id+".md";(self.root/p).write_text("skill "+id)
        return dict({"id":id,"version":"1","path":p,"sha256":artifact_digest(self.root,p),
                     "capabilities":["backend"],"providers":["codex"],"mandatory":False,
                     "estimated_tokens":100},**kw)
    def run_select(self):
        result=select(self.task,self.registry,self.evidence,self.root)
        self.assertFalse(result["authorizes_execution"]);self.assertFalse(result["injects_context"])
        return result
    def test_relevant_evidence_and_mandatory_first(self):
        r=self.run_select()
        self.assertEqual([x["id"] for x in r["selected"]],["safety","backend"])
        self.assertEqual(r["estimated_tokens"],200)
        self.assertNotIn("skill backend",str(r))
    def test_default_no_optional_without_evidence(self):
        self.evidence=[]
        self.assertEqual([x["id"] for x in self.run_select()["selected"]],["safety"])
    def test_mandatory_never_waived_by_budget_or_drift(self):
        self.task["token_budget"]=99
        self.assertEqual(self.run_select()["status"],"BLOCKED")
        self.task["token_budget"]=300
        (self.root/"safety.md").write_text("changed")
        self.assertEqual(self.run_select()["status"],"BLOCKED")
    def test_optional_version_drift_or_unreviewed_result(self):
        self.evidence[0]["version"]="other"
        self.assertEqual(len(self.run_select()["selected"]),1)
        self.evidence[0]["version"]="1"
        self.evidence[0]["independently_reviewed"]=False
        self.assertEqual(len(self.run_select()["selected"]),1)
    def test_proof_drift_and_provider_mismatch(self):
        (self.root/"proof.json").write_text("changed")
        self.assertEqual(len(self.run_select()["selected"]),1)
        self.task["provider"]="claude"
        self.assertEqual(self.run_select()["status"],"BLOCKED")
    def test_optional_context_ceiling_and_savings(self):
        self.task["token_budget"]=199
        self.assertEqual(len(self.run_select()["selected"]),1)
        self.task["token_budget"]=300
        self.evidence[0]["median_tokens_saved"]=100
        self.assertEqual(len(self.run_select()["selected"]),1)
    def test_missing_mandatory_or_duplicate_registry(self):
        self.task["mandatory_ids"].append("unknown")
        self.assertEqual(self.run_select()["status"],"BLOCKED")
        self.task["mandatory_ids"].pop()
        self.registry.append(self.registry[0])
        self.assertEqual(self.run_select()["status"],"BLOCKED")
