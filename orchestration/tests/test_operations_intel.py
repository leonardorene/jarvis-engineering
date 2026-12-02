from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from continuity_journal import ContinuityJournal, JournalError
from continuity_authority import artifact_digest
from operations_intel import record_incident, resolve_incident, incident_report, record_turn, record_quota, usage_report


class OperationsIntelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = ContinuityJournal(self.root)
        self.journal.initialize()

    def artifact(self, name):
        (self.root / name).write_text(name)
        return {name: artifact_digest(self.root, name)}

    def incident(self, occurrence="first", cls="native_observed"):
        return {"scope": "mission", "category": "ownership", "fingerprint": "create-failed-comment",
                "occurrence_ref": occurrence, "proof_class": cls, "observed_at": "2026-11-30T10:00:00Z",
                "impact": "unknown", "manifest": self.artifact(occurrence + ".json")}

    def resolution(self, **kw):
        return dict({"status": "resolved", "reviewer": "reviewer", "executor": "executor",
                     "checked_at": "2026-12-01T10:00:00Z", "revision": "a"*40,
                     "manifest": self.artifact("proof.json"), "control": "PASS",
                     "contraproof": "FAIL_EXPECTED", "impact_reconciled": True,
                     "proof_class": "native_observed"}, **kw)

    def turn(self, **kw):
        return dict({"provider": "codex", "account_id": "account", "turn_id": "t1",
                     "agent_id": "agent", "model": "model", "mission_id": "mission", "claim_id": None,
                     "phase": "implementation", "proof_class": "native_observed", "source_ref": "fixture:turn",
                     "observed_at": "2026-12-01T10:00:00Z",
                     "tokens": {"uncached_input": 100, "cached_input": 900, "cache_write": 0,
                                "output": 20, "reasoning_subset": 10}, "elapsed_seconds": 3,
                     "api_equivalent_usd": "0.12", "actual_usd": None}, **kw)

    def test_incident_dedupe_and_recurrence_not_erased(self):
        item = self.incident()
        first = record_incident(self.journal, item, self.root)
        self.assertEqual(record_incident(self.journal, item, self.root)["status"], "duplicate")
        with self.assertRaises(JournalError):
            record_incident(self.journal, {**item, "impact": "confirmed"}, self.root)
        resolve_incident(self.journal, first["id"], self.resolution(), self.root)
        record_incident(self.journal, self.incident("second"), self.root)
        group = incident_report(self.journal.read())[0]
        self.assertEqual((group["observed_native"], group["unresolved"]), (2, 1))
        self.assertEqual({row["status"] for row in group["occurrences"]}, {"open", "resolved"})

    def test_mitigation_not_resolution_and_offline_proof_cannot_promote_native(self):
        first = record_incident(self.journal, self.incident(), self.root)
        with self.assertRaises(JournalError):
            resolve_incident(self.journal, first["id"], self.resolution(proof_class="offline_fixture"), self.root)
        with self.assertRaises(ValueError):
            resolve_incident(self.journal, first["id"], self.resolution(impact_reconciled=False), self.root)
        resolve_incident(self.journal, first["id"], self.resolution(status="mitigated", impact_reconciled=False), self.root)
        self.assertEqual(incident_report(self.journal.read())[0]["unresolved"], 1)

    def test_historical_report_not_native_occurrence(self):
        record_incident(self.journal, self.incident(cls="historical_report"), self.root)
        result = incident_report(self.journal.read())[0]
        self.assertEqual((result["historical_reports"], result["observed_native"]), (1, 0))

    def test_turn_identity_dedupes_alias_and_preserves_missing_cost(self):
        first = record_turn(self.journal, self.turn())
        self.assertEqual(record_turn(self.journal, self.turn(provider="OpenAI Codex"))["id"], first["id"])
        with self.assertRaises(JournalError):
            record_turn(self.journal, self.turn(agent_id="other"))
        row = usage_report(self.journal.read(), proof_class="native_observed",
                           start="2026-12-01T00:00:00Z", end="2026-12-02T00:00:00Z")["groups"][0]
        self.assertEqual(row["processed_tokens_complete_turns"], 1020)
        self.assertEqual(row["money"]["api_equivalent_usd"]["observed_sum"], "0.12")
        self.assertIsNone(row["money"]["actual_usd"]["observed_sum"])

    def test_missing_telemetry_is_not_zero_or_estimated(self):
        row = self.turn()
        row["tokens"]["cached_input"] = None
        record_turn(self.journal, row)
        report = usage_report(self.journal.read(), proof_class="native_observed",
                              start="2026-12-01T00:00:00Z", end="2026-12-02T00:00:00Z")
        self.assertIsNone(report["groups"][0]["processed_tokens_complete_turns"])
        self.assertIsNone(report["groups"][0]["known_tokens"]["cached_input"]["sum"])
        self.assertIsNone(report["tokens_per_accepted"])

    def test_shared_quota_separate_from_tokens(self):
        record_quota(self.journal, {"provider": "codex", "account_id": "account", "window": "weekly",
                                   "resets_at": "2026-12-04T00:00:00Z", "sampled_at": "2026-12-01T10:00:00Z",
                                   "used_percent": 80, "source_ref": "fixture:quota", "proof_class": "native_observed"})
        report = usage_report(self.journal.read(), proof_class="native_observed",
                              start="2026-12-01T00:00:00Z", end="2026-12-02T00:00:00Z")
        self.assertEqual(report["turns"], 0)
        self.assertEqual(report["shared_quota_samples"][0]["attribution"], "shared_account_only")
        self.assertIsNone(report["tokens_per_accepted"])

    def test_invalid_token_and_currency_rejected(self):
        for value in (True, -1, float("nan")):
            row = self.turn()
            row["tokens"]["output"] = value
            with self.assertRaises(ValueError):
                record_turn(self.journal, row)
        with self.assertRaises(ValueError):
            record_turn(self.journal, self.turn(api_equivalent_usd="NaN"))
        row = self.turn()
        row["tokens"]["reasoning_subset"] = 21
        with self.assertRaises(ValueError):
            record_turn(self.journal, row)
