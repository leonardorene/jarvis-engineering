import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from role_router import recommend
from continuity_journal import ContinuityJournal
from budget_capacity import reserve
from test_budget_capacity import record, plan, DIGEST
from test_native_budget import NOW

ROOT = Path(__file__).resolve().parents[1]


class RoleRouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = ContinuityJournal(self.tmp.name)
        self.journal.initialize()
        self.records = [record(20), record(20)]
        self.records[1]["provider"] = "claude"
        self.records[0]["models"] = [{"model": "gpt-6.2-sol", "tier": "medium", "reasoning": ["medium", "high"]}]
        self.records[1]["models"] = [{"model": "sonnet", "tier": "medium", "reasoning": ["medium", "high"]},
                                     {"model": "opus", "tier": "high", "reasoning": ["high"]}]
        self.catalog = []
        for r in self.records:
            for m in r["models"]:
                self.catalog.append({**m, "provider": r["provider"], "account_id": "acct-1",
                                     "harness": r["provider"], "family": {"gpt-6.2-sol":"gpt-6.2",
                                     "sonnet":"sonnet","opus":"opus"}[m["model"]],
                                     "capabilities": ["code_edit", "review"], "origin": "telemetry_fresh",
                                     "source_ref": "fixture:catalog", "checked_at": "2026-11-29T19:15:00Z",
                                     "valid_until": "2026-11-29T19:30:00Z"})
        self.request = {"role": "executor", "complexity": "medium", "risk": "low",
                        "required_capabilities": ["code_edit"], "budgets": {"codex": plan(), "claude": plan()},
                        "suspended": False}

    def route(self):
        result = recommend(self.request, self.records, self.catalog, self.journal, NOW)
        self.assertFalse(result["authorizes_execution"])
        self.assertFalse(result["reservation_created"])
        self.assertFalse(result["native_identity_verified"])
        return result

    def test_preferred_roles_and_native_ids(self):
        self.assertEqual(self.route()["candidate"]["model"], "gpt-6.2-sol")
        self.request["role"] = "root"
        self.assertEqual(self.route()["reason"], "manual_root_pinned")
        self.request.update(role="reviewer", risk="critical", required_capabilities=["review"])
        result = self.route()["candidate"]
        self.assertEqual((result["model"], result["reasoning"], result["harness"]), ("opus", "high", "claude"))
        self.assertTrue(result["independent_agent_required"])
        self.assertEqual(len(self.journal.read()), 1)

    def test_economy_before_preference(self):
        self.records[0]["budget"]["windows"][1]["used_percent"] = 81
        self.assertEqual(self.route()["candidate"]["provider"], "claude")

    def test_no_fallback_below_high_tier(self):
        self.request.update(role="reviewer", risk="critical")
        self.catalog = [r for r in self.catalog if r["family"] != "opus"]
        self.assertEqual(self.route()["decision"], "defer")

    def test_harness_is_not_model_vendor(self):
        for row in self.catalog:
            row["harness"] = "copilot"
        self.assertEqual(self.route()["decision"], "defer")

    def test_stale_catalog_and_missing_capability(self):
        self.catalog[0]["valid_until"] = "2026-11-29T19:19:00Z"
        self.assertEqual(self.route()["candidate"]["provider"], "claude")
        self.request["required_capabilities"] = ["unknown"]
        self.assertEqual(self.route()["decision"], "defer")

    def test_account_and_model_binding(self):
        self.catalog[0]["account_id"] = "other"
        self.assertEqual(self.route()["candidate"]["provider"], "claude")
        self.catalog[0]["account_id"] = "acct-1"
        self.catalog[0]["reasoning"] = ["high"]
        self.assertEqual(self.route()["candidate"]["provider"], "claude")

    def test_no_budget_or_paid_usage_is_not_fallback(self):
        del self.request["budgets"]["codex"]
        self.records[1]["budget"]["additional_spend"]["state"] = "unknown"
        self.assertEqual(self.route()["decision"], "defer")

    def test_active_hold_reduces_capacity(self):
        self.records[0]["budget"]["windows"][1]["used_percent"] = 88
        self.assertEqual(reserve(self.journal, "other", DIGEST, self.records[0], plan(), NOW)["decision"], "held")
        self.request["budgets"].pop("claude")
        self.assertEqual(self.route()["decision"], "defer")

    def test_missing_or_corrupt_journal_never_means_empty_capacity(self):
        self.journal.anchor_path.unlink()
        self.assertEqual(self.route()["decision"], "defer")

    def test_suspended_and_duplicate_aliases(self):
        self.request["suspended"] = True
        self.assertEqual(self.route()["reason"], "mission_suspended")
        self.request["suspended"] = False
        self.records.append({**copy.deepcopy(self.records[0]), "provider":"OpenAI Codex"})
        self.assertEqual(self.route()["reason"], "unknown_or_duplicate_provider")

    def test_cli_defer_does_not_create_journal(self):
        root = Path(self.tmp.name)
        for name, value in (("request",self.request),("records",self.records),("catalog",self.catalog)):
            (root / (name+".json")).write_text(json.dumps(value))
        missing = root / "missing"
        p = subprocess.run([sys.executable,str(ROOT/"jarvis.py"),"route-role",str(root/"request.json"),
                            str(root/"records.json"),str(root/"catalog.json"),str(missing)],
                           capture_output=True,text=True,timeout=15)
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(json.loads(p.stdout)["decision"],"defer")
        self.assertFalse(missing.exists())

    def add_model(self, provider, model, tier, reasoning, family="reviewed-fixture"):
        record=next(r for r in self.records if r["provider"]==provider)
        data={"model":model,"tier":tier,"reasoning":reasoning}
        record["models"].append(data)
        exemplar=next(r for r in self.catalog if r["provider"]==provider)
        self.catalog.append({**exemplar,**data,"family":family})

    def test_economic_profile_and_fallback_order(self):
        self.add_model("codex","gpt-6-luna","low",["low","medium"])
        self.add_model("claude","haiku","low",["low"])
        self.request["complexity"]="low"
        out=self.route()
        self.assertEqual(out["routing_profile"],"executor_economy")
        self.assertEqual(out["candidate"]["model"],"gpt-6-luna")
        self.assertEqual(out["alternatives"][0]["model"],"haiku")
        self.request["risk"]="medium"
        out=self.route()
        self.assertEqual(out["routing_profile"],"executor_standard")
        self.assertEqual(out["candidate"]["model"],"gpt-6.2-sol")
        self.assertNotIn("gpt-6-luna",[r["model"] for r in out["alternatives"]])

    def test_same_subscription_budget_blocks_all_codex_models(self):
        self.add_model("codex","gpt-6.2-astra","high",["medium","high"])
        self.records[0]["budget"]["windows"][1]["used_percent"]=95
        out=self.route()
        self.assertEqual(out["candidate"]["provider"],"claude")
        self.assertFalse(any(r["provider"]=="codex" for r in out["alternatives"]))
        self.assertTrue(any(r["model"]=="gpt-6.2-astra" for r in out["excluded"]))

    def test_standard_review_uses_sonnet_then_sol_not_astra(self):
        self.add_model("codex","gpt-6.2-astra","high",["medium","high"])
        self.request.update(role="reviewer",required_capabilities=["review"])
        out=self.route()
        self.assertEqual(out["candidate"]["model"],"sonnet")
        self.assertEqual(out["alternatives"][0]["model"],"gpt-6.2-sol")
        self.assertTrue(all(r["independent_agent_required"] for r in [out["candidate"],*out["alternatives"]]))

    def test_unknown_exact_id_never_inferred_from_family(self):
        self.add_model("codex","unreviewed-gpt-6.2-new","high",["medium","high"],"gpt-6.2")
        out=self.route()
        self.assertIn({"provider":"codex","model":"unreviewed-gpt-6.2-new",
                       "reason":"model_not_in_reviewed_routing_profile"},out["excluded"])

    def test_advanced_never_downgrades_to_economy(self):
        self.add_model("codex","gpt-6-luna","low",["low","medium"])
        self.add_model("codex","gpt-6.2-astra","high",["medium","high"])
        self.request.update(complexity="high",risk="high")
        out=self.route()
        self.assertEqual(out["routing_profile"],"executor_advanced")
        self.assertEqual(out["candidate"]["model"],"opus")
        self.assertEqual(out["candidate"]["reasoning"],"high")
        self.assertEqual(out["alternatives"][0]["model"],"gpt-6.2-astra")

    def test_manual_root_no_silent_replacement(self):
        self.request["role"]="root"
        self.assertEqual(self.route()["reason"],"manual_root_pinned")
        self.request["suspended"]=True
        self.assertEqual(self.route()["reason"],"mission_suspended")
