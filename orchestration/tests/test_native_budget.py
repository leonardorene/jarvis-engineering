import copy
import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import providers
from providers import check_record, quota_view, select
from test_providers import fresh, EXAMPLES
from test_route_admission import AdmissionTests as _Base

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)


def with_budget(name='copilot', unit='credits', used=100, limit=1000, spend='disabled', reset='2026-12-01T00:00:00Z', kind='monthly'):
    r = fresh(name)
    r['quota'].update(state='unknown', used_percent=None) if unit != 'percent_of_window' else None
    window = {'kind': kind, 'unit': unit, 'resets_at': reset}
    if unit == 'percent_of_window': window.update(used_percent=used)
    elif unit != 'unknown': window.update(used=used, limit=limit)
    r['budget'] = {'additional_spend': spend, 'windows': [window], 'origin': 'telemetry_fresh', 'source_ref': 'test',
                   'checked_at': '2026-11-29T19:15:00Z', 'valid_until': '2026-11-29T19:30:00Z'}
    return r


class NativeBudgetTests(unittest.TestCase):
    def setUp(self):
        self.saved = copy.deepcopy(providers.POLICY['native_units'])
        providers.POLICY['native_units']['copilot'] = 'credits'  # simulates a unit verified from an official source (test only)

    def tearDown(self): providers.POLICY['native_units'] = self.saved

    def decision(self, rec): return select([rec], 'low', NOW)

    def test_verified_credit_budget_admits(self):
        r = with_budget(); self.assertEqual(check_record(r), [])
        self.assertEqual(self.decision(r)['decision'], 'admit')

    def test_1_unknown_unit_fails_closed(self):
        r = with_budget(unit='unknown'); self.assertEqual(check_record(r), [])
        self.assertEqual(self.decision(r)['decision'], 'defer')
        self.assertIn('unit unknown', ' '.join(quota_view(r, NOW)['reasons']))

    def test_1b_unverified_native_unit_is_rejected_and_never_enabled(self):
        providers.POLICY['native_units']['copilot'] = 'unverified'  # the shipped policy
        r = with_budget(); self.assertTrue(any('not verified' in e for e in check_record(r)))
        self.assertEqual(self.decision(r)['decision'], 'defer')
        providers.POLICY['native_units'].pop('copilot')  # unlisted provider
        self.assertTrue(check_record(r))

    def test_shipped_policy_does_not_enable_copilot(self):
        self.assertEqual(self.saved['copilot'], 'unverified')

    def test_2_stale_telemetry(self):
        for change in ('expired', 'cached', 'unknown'):
            with self.subTest(change=change):
                r = with_budget()
                if change == 'expired': r['budget']['valid_until'] = '2026-11-29T19:19:00Z'
                if change == 'cached': r['budget']['origin'] = 'telemetry_cached'
                if change == 'unknown': r['budget'].update(origin='unknown', source_ref=None, checked_at=None, valid_until=None)
                self.assertEqual(self.decision(r)['decision'], 'defer')

    def test_3_insufficient_balance(self):
        self.assertEqual(self.decision(with_budget(used=799))['decision'], 'admit')
        for used in (800, 950, 1000):  # at or inside the 20% reserve
            with self.subTest(used=used): self.assertEqual(self.decision(with_budget(used=used))['decision'], 'defer')
        self.assertEqual(quota_view(with_budget(used=1000), NOW)['state'], 'exhausted')

    def test_4_monthly_renewal(self):
        r = with_budget(reset='2026-11-29T19:00:00Z')  # window ended before the sample was used
        self.assertEqual(self.decision(r)['decision'], 'defer')
        self.assertIn('renewed', ' '.join(quota_view(r, NOW)['reasons']))
        r = with_budget(reset=None); self.assertEqual(self.decision(r)['decision'], 'defer')
        self.assertEqual(self.decision(with_budget(reset='2026-12-29T00:00:00Z', used=10))['decision'], 'admit')  # fresh sample of the new window

    def test_5_potential_additional_charge(self):
        for spend in ('enabled', 'unknown'):
            with self.subTest(spend=spend):
                r = with_budget(spend=spend); self.assertEqual(self.decision(r)['decision'], 'defer')
                self.assertIn('additional paid', ' '.join(quota_view(r, NOW)['reasons']))
        self.assertEqual(self.decision(with_budget(spend='disabled'))['decision'], 'admit')

    def test_6_no_mixing_of_credits_and_percentages(self):
        r = with_budget(); r['budget']['windows'][0]['used_percent'] = 10; self.assertTrue(check_record(r))
        r = with_budget(); r['quota'].update(state='usable', used_percent=10); self.assertTrue(check_record(r))
        r = with_budget(unit='percent_of_window', used=10); self.assertTrue(check_record(r))  # percent unit where credits are verified
        r = with_budget(); r['budget']['windows'][0].update(used=None); self.assertTrue(check_record(r))
        r = with_budget(); r['budget']['windows'][0]['limit'] = 0; self.assertTrue(check_record(r))
        r = with_budget(); r['budget']['windows'].append(dict(r['budget']['windows'][0])); self.assertTrue(check_record(r))  # duplicate window

    def test_every_window_must_pass(self):
        r = with_budget(); r['budget']['windows'].append({'kind': 'weekly', 'unit': 'credits', 'used': 990, 'limit': 1000, 'resets_at': '2026-12-01T00:00:00Z'})
        self.assertEqual(self.decision(r)['decision'], 'defer')

    def test_7_legacy_adapters_unchanged(self):
        for r in EXAMPLES: self.assertEqual(check_record(r), [], r['provider'])
        legacy = fresh('codex'); self.assertIs(quota_view(legacy, NOW), legacy['quota'])
        self.assertEqual(self.decision(legacy)['decision'], 'admit')
        legacy['quota']['used_percent'] = 81; self.assertEqual(self.decision(legacy)['decision'], 'defer')
        for name in ('claude', 'codex'):  # percent-native budgets keep working and agree with the legacy quota
            r = with_budget(name, 'percent_of_window', used=10, kind='five_hour'); r['quota']['used_percent'] = 10
            self.assertEqual(check_record(r), [], name); self.assertEqual(self.decision(r)['decision'], 'admit')
            r['budget']['windows'][0]['used_percent'] = 30; self.assertTrue(check_record(r))  # conflicting percentages
            r = with_budget(name, 'percent_of_window', used=10, kind='five_hour', spend='unknown'); self.assertEqual(self.decision(r)['decision'], 'defer')
            r = with_budget(name, 'credits'); self.assertTrue(check_record(r))  # credits are not a claude/codex unit


class NativeBudgetAdmissionTests(_Base):
    def setUp(self):
        super().setUp()
        self.saved = copy.deepcopy(providers.POLICY['native_units']); providers.POLICY['native_units']['a'] = 'credits'
        self.records = [with_budget('a'), fresh('b', tier='medium')]

    def tearDown(self): providers.POLICY['native_units'] = self.saved

    def test_admission_uses_the_native_budget(self):
        self.assertEqual(self.run_route()['candidate']['provider'], 'a')
        self.records[0]['budget']['additional_spend'] = 'unknown'
        result = self.run_route(); self.assertEqual(result['candidate']['provider'], 'b')
        self.assertIn('additional paid', ' '.join(x['rationale'] for x in result['records'] if x['candidate']['provider'] == 'a'))
        self.records = self.records[:1]; self.assertEqual(self.run_route()['decision'], 'defer')

    def test_admission_renewal_and_balance(self):
        self.records[0]['budget']['windows'][0]['resets_at'] = '2026-11-29T19:00:00Z'
        self.assertEqual(self.run_route()['candidate']['provider'], 'b')
        self.records[0] = with_budget('a', used=900); self.assertEqual(self.run_route()['candidate']['provider'], 'b')


del _Base  # run the inherited admission tests only through test_route_admission

if __name__ == '__main__': unittest.main()
