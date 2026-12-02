from datetime import timedelta
from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from traycer_shadow import inspect_capture, shadow_route
from continuity_journal import ContinuityJournal
from test_native_budget import NOW
import test_traycer_adapter
from test_budget_capacity import plan

def ms(dt): return int(dt.timestamp()*1000)

class TraycerShadowTests(unittest.TestCase):
    def capture(self,p="codex"):
        sample=NOW-timedelta(minutes=2)
        window=lambda used,minutes:{"usedPercent":used,"durationMinutes":minutes,
                                  "resetsAt":ms(sample+timedelta(minutes=minutes))}
        limits={"provider":p,"available":True}
        if p=="codex":
            limits.update(primary=window(45,300),secondary=window(81,10080),
                          credits={"balance":"0","hasCredits":False})
        else:
            limits.update(fiveHour=window(36,300),sevenDay=window(60,10080),
                          extraUsage={"isEnabled":False,"monthlyLimit":2000})
        return {"provider":p,"harness":p,"checked_at":NOW.isoformat(),"source_ref":"fixture",
                "models_text":"fixture-model [reasoningEffort: medium|high]",
                "profiles":{"providerId":p,"profiles":[{"selection":{"kind":"ambient"},"label":"Terminal account"}]},
                "rate_limits":{"rateLimits":limits,"usageUpdatedAt":ms(sample)}}
    def read(self,row):
        result=inspect_capture(row,NOW)
        self.assertFalse(result["authorizes_execution"])
        self.assertIsNone(result["account_id"])
        self.assertFalse(result["additional_spend_verified"])
        return result
    def test_reported_shapes_and_unproven_identity(self):
        for p,used in (("codex",81),("claude",60)):
            result=self.read(self.capture(p))
            self.assertEqual(result["status"],"SHADOW_PARTIAL",result)
            self.assertEqual(result["windows"]["weekly"]["used_percent"],used)
            self.assertEqual(result["sample_granularity"],"aggregate_provider_response")
            self.assertIsNone(result["models"][0]["tier"])
    def test_window_duration_not_inferred_from_primary(self):
        row=self.capture()
        row["rate_limits"]["rateLimits"]["primary"]["durationMinutes"]=60
        self.assertEqual(self.read(row)["status"],"BLOCKED")
    def test_stale_sample_even_with_fresh_fetch(self):
        row=self.capture();row["rate_limits"]["usageUpdatedAt"]=ms(NOW-timedelta(minutes=16))
        self.assertEqual(self.read(row)["status"],"BLOCKED")
    def test_scoped_limit_preserved_as_gap(self):
        row=self.capture("claude");row["rate_limits"]["rateLimits"]["sevenDayOpus"]={"usedPercent":95}
        self.assertIn("additional_model_or_limit_constraints_unresolved",self.read(row)["gaps"])
    def test_ambiguous_profile_or_unknown_model_line(self):
        row=self.capture();row["profiles"]["profiles"]*=2
        self.assertEqual(self.read(row)["status"],"BLOCKED")
        row=self.capture();row["models_text"]="model [reasoningEffort: unrecognized]"
        self.assertEqual(self.read(row)["status"],"BLOCKED")
    def test_copilot_no_native_budget(self):
        row=self.capture();row["provider"]=row["harness"]=row["profiles"]["providerId"]="copilot"
        result=self.read(row)
        self.assertIn("native_copilot_budget_unverified",result["gaps"])
        self.assertEqual(result["windows"],{})
    def test_shadow_caller_never_promotes_import(self):
        fixture=test_traycer_adapter.TraycerAdapterTests();fixture.setUp()
        try:
            journal=ContinuityJournal(fixture.root);journal.initialize()
            req={"role":"executor","complexity":"medium","risk":"low","required_capabilities":["code_edit"],
                 "budgets":{"codex":plan()},"suspended":False}
            result=shadow_route(req,fixture.snapshot,fixture.mapping,fixture.root,journal,NOW)
            self.assertEqual(result["normalization"]["status"],"SHADOW_READY")
            self.assertEqual(result["routing"]["decision"],"defer")
            self.assertFalse(result["dispatch_attempted"])
            self.assertEqual(len(journal.read()),1)
        finally:
            fixture.doCleanups()
