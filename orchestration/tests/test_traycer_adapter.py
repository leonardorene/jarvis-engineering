import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from continuity_authority import artifact_digest
from traycer_adapter import normalize
from test_native_budget import NOW
import providers


class TraycerAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "model-review.json").write_text("synthetic reviewed model")
        self.aid = "sha256:" + "a" * 64
        self.row = {"provider": "codex", "harness": "codex", "source_ref": "fixture:read",
                    "checked_at": "2026-11-29T19:15:00Z", "sampled_at": "2026-11-29T19:14:00Z",
                    "account": {"id": self.aid, "kind": "provider_account", "source_ref": "fixture:account",
                                "checked_at": "2026-11-29T19:15:00Z"},
                    "auth_state": "authenticated", "availability_state": "usable",
                    "windows": [{"kind": "five_hour", "unit": "percent_of_window", "usedPercent": 45,
                                 "resetsAt": "2026-11-29T23:00:00Z"},
                                {"kind": "weekly", "unit": "percent_of_window", "usedPercent": 81,
                                 "resetsAt": "2026-12-04T00:00:00Z"}],
                    "models": [{"model": "fixture-codex", "reasoning": ["medium", "high"]}],
                    "spend": {"account_id": self.aid, "state": "disabled", "limit": 0,
                              "evidence": "spend_limit_zero", "source_ref": "fixture:spend",
                              "checked_at": "2026-11-29T19:15:00Z"}}
        self.snapshot = {"version": "1.0", "providers": [self.row]}
        self.mapping = {"version": "1.0", "entries": [{"provider": "codex", "harness": "codex",
                        "model": "fixture-codex", "family": "gpt-6.2", "tier": "medium",
                        "capabilities": ["code_edit"], "source_ref": "fixture:map",
                        "review_manifest": {"model-review.json": artifact_digest(self.root, "model-review.json")}}]}

    def adapt(self):
        out = normalize(self.snapshot, self.mapping, self.root, NOW)
        self.assertFalse(out["authorizes_execution"])
        self.assertFalse(out["native_identity_verified"])
        self.assertFalse(out["writes_live_registry"])
        return out

    def blocked(self):
        out = self.adapt()
        self.assertEqual(out["status"], "BLOCKED", out)
        self.assertEqual(out["records"], [])

    def test_canonical_shape_and_shadow_only(self):
        out = self.adapt()
        self.assertEqual(out["status"], "SHADOW_READY", out)
        r = out["records"][0]
        self.assertEqual(providers.check_record(r), [])
        self.assertFalse(r["routing"]["auto_enabled"])
        self.assertEqual(r["budget"]["windows"][1]["used_percent"], 81)
        self.assertEqual(r["quota"]["used_percent"], 45)
        self.assertEqual(r["budget"]["valid_until"], "2026-11-29T19:29:00+00:00")
        self.assertEqual(out["catalog"][0]["origin"], "operator_observed")
        self.assertEqual(providers.select([r], "medium", NOW)["decision"], "defer")

    def test_terminal_account_is_not_stable_identity(self):
        self.row["account"]["id"] = "Terminal account"
        self.blocked()

    def test_missing_sample_not_replaced_by_fetch_time(self):
        self.row["sampled_at"] = None
        self.blocked()
        self.row["sampled_at"] = "2026-11-29T19:00:00Z"
        self.blocked()

    def test_units_reset_and_duplicate_windows(self):
        original = copy.deepcopy(self.row["windows"])
        for change in ({"unit": "credits"}, {"usedPercent": True}, {"usedPercent": float("nan")},
                       {"resetsAt": "2026-11-29T19:20:00Z"}, {"resetsAt": "2099-01-01T00:00:00Z"},
                       {"kind": "weekly"}):
            self.row["windows"] = copy.deepcopy(original)
            self.row["windows"][0].update(change)
            self.blocked()
        self.row["windows"] = original[:1]
        self.blocked()

    def test_extra_off_without_zero_limit_is_insufficient(self):
        original = self.row["spend"].copy()
        for change in ({"limit": None}, {"limit": False}, {"evidence": "declared"},
                       {"state": "enabled"}, {"account_id": "sha256:"+"b"*64}):
            self.row["spend"] = {**original, **change}
            self.blocked()

    def test_unknown_model_is_not_inferred_from_name(self):
        self.row["models"].append({"model": "codex-gpt-6.2-new", "reasoning": ["high"]})
        out = self.adapt()
        self.assertEqual(out["status"], "SHADOW_PARTIAL")
        self.assertEqual(len(out["catalog"]), 1)
        self.row["models"] = self.row["models"][1:]
        self.blocked()

    def test_map_artifact_drift_blocks(self):
        (self.root / "model-review.json").write_text("changed")
        self.blocked()

    def test_copilot_harness_is_not_vendor(self):
        self.row["harness"] = "copilot"
        self.blocked()
        self.row["provider"] = "copilot"
        self.blocked()

    def test_duplicate_provider_aliases_block(self):
        self.snapshot["providers"].append({**self.row, "provider": "OpenAI Codex"})
        self.blocked()

    def test_expired_or_unavailable_account(self):
        self.row["auth_state"] = "unknown"
        self.blocked()
        self.row["auth_state"] = "authenticated"
        self.row["account"]["checked_at"] = "2026-11-29T19:00:00Z"
        self.blocked()
