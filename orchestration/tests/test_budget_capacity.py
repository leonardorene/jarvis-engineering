import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from budget_capacity import evaluate, reserve, reconcile, _hold_digest, active_holds, remaining_work, EVENT
from continuity_journal import ContinuityJournal
from test_native_budget import rec, NOW, CHECKED, ISO
import providers

ROOT = Path(__file__).resolve().parents[1]
DIGEST = "sha256:" + "a" * 64


def record(weekly=88, short=10):
    r = rec("codex", used=short)
    r["budget"]["windows"][1]["used_percent"] = weekly
    r["budget"]["sampled_at"] = ISO(CHECKED)
    r["quota"]["sampled_at"] = ISO(CHECKED)
    return r


def plan(work=1):
    return {kind: {"work_pp": work, "latency_pp": 2, "closeout_pp": 1}
            for kind in ("five_hour", "weekly")}


class CapacityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = ContinuityJournal(self.tmp.name)
        self.journal.initialize()

    def check(self, expected, r=None, p=None, holds=()):
        out = evaluate(record() if r is None else r, plan() if p is None else p, holds, NOW)
        self.assertEqual(out["decision"], expected, out)
        self.assertIs(out["authorizes_execution"], False)
        return out

    def hold(self, ident="first", r=None, p=None):
        out = reserve(self.journal, ident, DIGEST, record() if r is None else r,
                      plan() if p is None else p, NOW)
        self.assertIs(out["authorizes_execution"], False)
        return out

    def test_bounded_weekly_plan_and_legacy_gate_stay_separate(self):
        r = record(90)
        self.assertEqual(providers.select([r], "low", NOW)["decision"], "defer")
        result = self.check("capacity_candidate", r)
        self.assertEqual(result["windows"]["weekly"]["remaining_pp"], 1)
        self.check("defer", record(92))
        self.check("defer", record(95))

    def test_short_window_is_independent_and_dominant(self):
        self.check("defer", record(60, 77))
        self.check("defer", record(60, 80))
        self.check("capacity_candidate", record(60, 76))

    def test_stricter_legacy_short_reading_is_not_discarded(self):
        r = record(60, 76)
        r["quota"]["used_percent"] = 76.5
        self.assertEqual(providers.native_percent_usage(r)["five_hour"], 76.5)
        self.check("defer", r)

    def test_plan_requires_two_complete_native_windows_and_margins(self):
        p = plan()
        del p["weekly"]
        self.check("defer", p=p)
        for field, value in (("work_pp", 0), ("latency_pp", 0), ("closeout_pp", 0),
                             ("work_pp", float("nan")), ("work_pp", True)):
            with self.subTest(field=field, value=value):
                p = plan()
                p["weekly"][field] = value
                self.check("defer", p=p)

    def test_requires_fresh_actual_sample_not_only_fetch(self):
        r = record()
        del r["budget"]["sampled_at"]
        self.check("defer", r)
        r = record()
        r["quota"]["sampled_at"] = "2026-11-29T18:00:00Z"
        self.check("defer", r)
        r = record()
        r["auth"]["checked_at"] = "2026-11-29T18:00:00Z"
        self.check("defer", r)

    def test_legacy_unverified_or_paid_provider_cannot_hold(self):
        r = record()
        del r["budget"]
        self.check("defer", r)
        r = record()
        r["provider"] = "standin"
        self.check("defer", r)
        r = record()
        r["budget"]["additional_spend"]["state"] = "unknown"
        self.check("defer", r)
        r = record()
        r["auth"]["account_id"] = "other"
        self.check("defer", r)

    def test_two_individually_fitting_missions_cannot_overbook(self):
        self.check("capacity_candidate")
        first = self.hold()
        self.assertEqual(first["decision"], "held", first)
        second = self.hold("second")
        self.assertEqual(second["decision"], "defer", second)
        self.assertEqual(len([e for e in self.journal.read() if e["kind"] == EVENT]), 1)

    def test_aliases_share_same_capacity(self):
        self.assertEqual(self.hold()["decision"], "held")
        alias = record()
        alias["provider"] = "OpenAI Codex"
        self.assertEqual(self.hold("alias", alias)["decision"], "defer")

    def test_distinct_accounts_do_not_mix_holds(self):
        self.assertEqual(self.hold()["decision"], "held")
        r = record()
        r["auth"]["account_id"] = r["budget"]["account_id"] = r["budget"]["additional_spend"]["account_id"] = "acct-2"
        self.assertEqual(self.hold("other", r)["decision"], "held")

    def test_reset_does_not_release_orphan_reservation(self):
        self.assertEqual(self.hold()["decision"], "held")
        r = record(20)
        r["budget"]["windows"][0]["resets_at"] = "2026-11-29T23:15:00Z"
        out = self.hold("after-reset", r)
        self.assertEqual(out["reason"], "unreconciled_reservation_across_reset")
        self.assertEqual(len(self.journal.read()), 2)

    def test_original_work_remaining_does_not_reset_or_infer_attribution(self):
        self.assertEqual(self.hold(p=plan(3))["decision"], "held")
        hold = active_holds(self.journal.read())["budget:reserve:first"]
        current = record()
        current["quota"]["used_percent"] = current["budget"]["windows"][0]["used_percent"] = 12
        self.assertEqual(remaining_work(hold, current)["five_hour"]["work_pp"], 1)
        current["quota"]["used_percent"] = current["budget"]["windows"][0]["used_percent"] = 13
        self.assertIsNone(remaining_work(hold, current))
        current["quota"]["used_percent"] = current["budget"]["windows"][0]["used_percent"] = 9
        self.assertIsNone(remaining_work(hold, current))

    def test_duplicate_id_does_not_increase_capacity(self):
        self.assertEqual(self.hold()["decision"], "held")
        self.assertEqual(self.hold()["reason"], "reservation_already_exists")
        self.assertEqual(len(self.journal.read()), 2)

    def test_malformed_prior_hold_blocks_all_new_capacity(self):
        self.check("defer", holds=[{"account_id": "acct-1"}])

    def reconcile_fixture(self, **overrides):
        def observe(rid, hold):
            sample = record(20)
            sample["budget"]["checked_at"] = "2026-11-29T19:19:00Z"
            sample["budget"]["sampled_at"] = "2026-11-29T19:19:00Z"
            return dict({"source": "trusted_offline_fixture", "reservation_event": rid,
                         "hold_digest": _hold_digest(hold), "quiescent": True,
                         "effects_reconciled": True, "never_started_verified": True,
                         "proof_ref": "fixture:reconciliation", "settled_at": "2026-11-29T19:17:00Z",
                         "checked_at": "2026-11-29T19:20:00Z", "provider_record": sample},
                        **overrides)
        return reconcile(self.journal, "first", "reconcile-1", observe, lambda: NOW)

    def test_orphan_hold_requires_reconciliation_before_release(self):
        self.assertEqual(self.hold()["decision"], "held")
        self.assertEqual(self.reconcile_fixture(never_started_verified=False)["decision"], "defer")
        self.assertEqual(self.reconcile_fixture(quiescent=False)["decision"], "defer")
        self.assertEqual(self.reconcile_fixture(effects_reconciled=False)["decision"], "defer")
        self.assertEqual(self.reconcile_fixture(settled_at="2026-11-29T19:19:00Z")["decision"], "defer")
        self.assertEqual(self.reconcile_fixture(provider_record=record())["decision"], "defer")
        self.assertEqual(self.reconcile_fixture()["decision"], "released")
        self.assertEqual(active_holds(self.journal.read()), {})
        self.assertEqual(self.reconcile_fixture()["decision"], "defer")
        self.assertEqual(self.hold("second")["decision"], "held")
        self.assertEqual(len(self.journal.read()), 4)

    def test_simultaneous_reservations_do_not_overbook(self):
        worker = """import json, sys
from datetime import datetime
from continuity_journal import ContinuityJournal
from budget_capacity import reserve
record, plan, now = json.loads(sys.argv[3])
result = reserve(ContinuityJournal(sys.argv[1]), sys.argv[2], 'sha256:'+'a'*64, record, plan, datetime.fromisoformat(now))
print(json.dumps(result))
"""
        input_data = json.dumps([record(), plan(), NOW.isoformat()])
        processes = [subprocess.Popen([sys.executable, "-c", worker, self.tmp.name,
                                      str(i), input_data], cwd=ROOT, text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                     for i in range(6)]
        results = []
        try:
            for process in processes:
                out, err = process.communicate(timeout=15)
                self.assertEqual(process.returncode, 0, err)
                results.append(json.loads(out))
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        self.assertEqual(sum(r["decision"] == "held" for r in results), 1, results)
        self.assertTrue(all(not r["authorizes_execution"] for r in results))
        self.assertEqual(len(self.journal.read()), 2)
