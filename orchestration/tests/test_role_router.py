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
        self.records[0]["models"] = [{"model": "fixture-codex", "tier": "medium", "reasoning": ["medium", "high"]}]
        self.records[1]["models"] = [{"model": "fixture-sonnet", "tier": "medium", "reasoning": ["medium", "high"]},
                                     {"model": "fixture-opus", "tier": "high", "reasoning": ["high"]}]
        self.catalog = []
        for r in self.records:
            for m in r["models"]:
                self.catalog.append({**m, "provider": r["provider"], "account_id": "acct-1",
                                     "harness": r["provider"], "family": {"fixture-codex":"gpt-6.2",
                                     "fixture-sonnet":"sonnet","fixture-opus":"opus"}[m["model"]],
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
        self.assertEqual(self.route()["candidate"]["model"], "fixture-codex")
        self.request["role"] = "root"
        self.assertEqual(self.route()["candidate"]["model"], "fixture-sonnet")
        self.request.update(role="reviewer", risk="critical", required_capabilities=["review"])
        result = self.route()["candidate"]
        self.assertEqual((result["model"], result["reasoning"], result["harness"]), ("fixture-opus", "high", "claude"))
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
