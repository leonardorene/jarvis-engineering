from datetime import timedelta
from pathlib import Path
import sys, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from traycer_shadow import inspect_capture, inspect_package
import test_traycer_shadow

class TraycerCaptureRegressionTests(unittest.TestCase):
    def package(self):
        fixture=test_traycer_shadow.TraycerShadowTests()
        mcp={}
        for p in ("claude","codex","copilot"):
            row=fixture.capture("claude" if p=="claude" else "codex")
            profile=row["profiles"]["profiles"][0]
            profile.update(authStatus="authenticated",usageUpdatedAt=row["rate_limits"]["usageUpdatedAt"])
            row["profiles"]["providerId"]="claude-code" if p=="claude" else p
            row["rate_limits"]["rateLimits"]["provider"]="claude-code" if p=="claude" else p
            if p=="copilot":
                row["rate_limits"]["rateLimits"]={"provider":"copilot","available":False,"reason":"unsupported_provider"}
            else:
                lines=(["default [low|medium|high|xhigh|max] [fastMode]", "sonnet [low|medium|high|xhigh|max]", "claude-haiku-4-5-20251001"]
                       if p=="claude" else ["gpt-6.2-sol [low|medium|high|xhigh|max|ultra] [fastMode]", "gpt-6-luna [low|medium|high|xhigh|max] [fastMode]"])
                mcp["list_harness_models("+p+")"]={"format":"reported capture shape","lines":lines}
            mcp["list_provider_profiles("+p+")"]=row["profiles"]
            mcp["get_provider_profile_rate_limits("+p+", ambient)"]=row["rate_limits"]
        return {"package":"traycer-real-responses-sanitized","traycer_cli":"1.5.4",
                "collected_at_local":test_traycer_shadow.NOW.isoformat(),"mcp":mcp}

    def test_package_replay_not_fresh(self):
        result=inspect_package(self.package())
        self.assertEqual(result["status"],"REPLAY_PARTIAL",result)
        self.assertFalse(result["authorizes_execution"])
        self.assertEqual(result["providers"]["claude"]["windows"]["weekly"]["used_percent"],60)
        self.assertEqual(result["providers"]["codex"]["windows"]["weekly"]["used_percent"],81)
        for row in result["providers"].values():
            self.assertFalse(row["live_freshness_verified"])
            self.assertNotIn("valid_until",row)
            self.assertIsNone(row["account_id"])

    def test_native_effort_and_fast_mode_not_promoted(self):
        result=inspect_package(self.package())
        codex=result["providers"]["codex"]["models"][0]
        self.assertEqual(codex["native_reasoning"],["low","medium","high","xhigh","max","ultra"])
        self.assertEqual(codex["reasoning"],["low","medium","high","xhigh"])
        self.assertTrue(codex["fast_mode_available"])
        self.assertIsNone(codex["tier"])
        self.assertEqual(result["providers"]["claude"]["models"][2]["reasoning"],[])

    def test_missing_copilot_catalog_is_not_empty_verified_catalog(self):
        row=inspect_package(self.package())["providers"]["copilot"]
        self.assertIn("model_catalog_not_captured",row["gaps"])
        self.assertIn("native_copilot_budget_unverified",row["gaps"])

    def test_profile_and_limit_sample_mismatch(self):
        package=self.package()
        package["mcp"]["list_provider_profiles(codex)"]["profiles"][0]["usageUpdatedAt"]+=1
        row=inspect_package(package)["providers"]["codex"]
        self.assertEqual(row["status"],"BLOCKED")
        self.assertIn("profile_and_quota_sample_mismatch",row["gaps"])

    def test_unknown_native_effort_and_multiline_entry_fail_closed(self):
        package=self.package()
        package["mcp"]["list_harness_models(claude)"]["lines"]=["sonnet [ultra]"]
        self.assertEqual(inspect_package(package)["providers"]["claude"]["status"],"BLOCKED")
        package["mcp"]["list_harness_models(claude)"]["lines"]=["sonnet\nopus"]
        self.assertEqual(inspect_package(package)["status"],"BLOCKED")

    def test_stale_live_capture_remains_blocked(self):
        fixture=test_traycer_shadow.TraycerShadowTests()
        result=inspect_capture(fixture.capture(),test_traycer_shadow.NOW+timedelta(minutes=30))
        self.assertEqual(result["status"],"BLOCKED")
