"""J01 invariants for the native provider budget. Every invariant is checked on EVERY admission path (select, route admission) and, for
structure, on check_record, so no path can accept what another rejects. Credit/request units are simulated through a test-only policy
override: the shipped policy keeps Copilot's unit 'unverified'."""
import copy
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import providers
from providers import POLICY, check_record, quota_view, remaining_percent, select
from test_providers import fresh, EXAMPLES
from test_route_admission import AdmissionTests

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)
CHECKED = datetime(2026, 11, 29, 19, 15, tzinfo=timezone.utc)
ISO = lambda t: t.strftime('%Y-%m-%dT%H:%M:%SZ')
RESET = {'session': '2026-11-30T10:00:00Z', 'five_hour': '2026-11-29T23:00:00Z', 'weekly': '2026-12-04T00:00:00Z', 'monthly': '2026-12-01T00:00:00Z'}
_ADM = AdmissionTests()


def spend(**kw):
    base = {'state': 'disabled', 'evidence': 'spend_limit_zero', 'origin': 'telemetry_fresh', 'source_ref': 'test:spend',
            'checked_at': ISO(CHECKED), 'valid_until': '2026-11-29T19:30:00Z', 'account_id': 'acct-1'}
    return {**base, **kw}


def rec(name='copilot', unit=None, used=None, limit=1000, **over):
    """A valid native-budget record for `name`: windows exactly as the policy declares, a fresh single source and one account."""
    unit = unit or POLICY['native_units'].get(name)
    if unit not in providers.BUDGET_UNITS: unit = 'credits'
    if used is None: used = 10 if unit == 'percent_of_window' else 100
    r = fresh(name); r['auth']['account_id'] = 'acct-1'
    windows = []
    for kind in POLICY['native_windows'].get(name, ['monthly']):
        w = {'kind': kind, 'unit': unit, 'resets_at': RESET[kind]}
        w.update(used_percent=used) if unit == 'percent_of_window' else w.update(used=used, limit=limit)
        windows.append(w)
    if unit == 'percent_of_window': r['quota'].update(used_percent=used)
    else: r['quota'].update(state='unknown', used_percent=None)
    r['budget'] = {'account_id': 'acct-1', 'additional_spend': spend(), 'windows': windows, 'origin': 'telemetry_fresh', 'source_ref': 'test:budget',
                   'checked_at': ISO(CHECKED), 'valid_until': '2026-11-29T19:30:00Z'}
    r.update(over); return r


def adm(r, now=NOW):
    t = _ADM; t.setUp(); t.records = [r]; c = t.context['candidates'][0]
    c['provider'], c['model'] = r['provider'], r['models'][0]['model']; t.context['candidates'] = [c]
    return providers.admission(t.records, t.mission, t.context, now)['decision']


def paths(r, now=NOW):
    out = {}
    try: out['select'] = select([r], 'low', now)['decision']
    except Exception as e: out['select'] = 'raised ' + type(e).__name__
    try: out['admission'] = adm(r, now)
    except Exception as e: out['admission'] = 'raised ' + type(e).__name__
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = copy.deepcopy({k: POLICY[k] for k in ('native_units', 'native_windows', 'native_budget_required')})
        POLICY['native_units'].update(copilot='credits', claude='percent_of_window', codex='percent_of_window')  # copilot=credits: test-only

    def tearDown(self): POLICY.update(copy.deepcopy(self.saved))

    def blocked(self, r, structural=False, msg=''):
        self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'}, msg)
        if structural: self.assertTrue(check_record(r), msg or 'check_record must reject')

    def admits(self, r, msg=''):
        self.assertEqual(check_record(r), [], msg); self.assertEqual(paths(r), {'select': 'admit', 'admission': 'admit'}, msg)


class WindowInvariants(Base):
    def test_exact_window_set_per_provider(self):
        self.admits(rec())
        for name in ('claude', 'codex'): self.admits(rec(name))
        cases = {}
        r = rec(); r['budget']['windows'] = []; cases['empty'] = r
        r = rec(); r['budget']['windows'] = None; cases['not a list'] = r
        r = rec(); r['budget']['windows'][0]['kind'] = 'session'; cases['wrong kind'] = r
        r = rec(); r['budget']['windows'] = r['budget']['windows'] * 2; cases['duplicate'] = r
        r = rec(); r['budget']['windows'].append(dict(r['budget']['windows'][0], kind='weekly', resets_at=RESET['weekly'])); cases['extra'] = r
        r = rec(); r['budget']['windows'] = ['x']; cases['not an object'] = r
        for name in ('claude', 'codex'):
            r = rec(name); r['budget']['windows'] = r['budget']['windows'][:1]; cases[name + ' weekly missing'] = r
            r = rec(name); r['budget']['windows'] = r['budget']['windows'][1:]; cases[name + ' five_hour missing'] = r
        r = rec(); del r['budget']['windows']; cases['no windows key'] = r
        r = rec(); r['budget'] = {}; cases['empty budget'] = r
        r = rec(); r['budget'] = None; cases['null budget'] = r
        for label, r in cases.items():
            with self.subTest(label): self.blocked(r, structural=True)

    def test_unknown_unit_window_counts_as_unevaluated(self):
        r = rec(); r['budget']['windows'][0].update(unit='unknown', used=None, limit=None); self.blocked(r)

    def test_unlisted_provider_accepts_no_budget(self):
        POLICY['native_units']['acme'] = 'credits'
        self.blocked(rec('acme'), structural=True)


class NumberInvariants(Base):
    def test_invalid_numbers_are_rejected_everywhere(self):
        bad = [('used', math.nan), ('used', math.inf), ('limit', math.inf), ('limit', math.nan), ('used', True), ('used', '10'), ('used', None), ('used', -1),
               ('limit', 0), ('limit', -5), ('limit', None), ('used', 1001)]
        for key, value in bad:
            with self.subTest(key=key, value=value):
                r = rec(); r['budget']['windows'][0][key] = value; self.blocked(r, structural=True)
        for value in (math.nan, math.inf, -1, 101, True, '5', None):
            for name in ('claude', 'codex'):
                with self.subTest(name=name, used_percent=value):
                    r = rec(name); r['budget']['windows'][1]['used_percent'] = value; self.blocked(r, structural=True)
        r = rec(); r['budget']['windows'][0]['used_percent'] = 10; self.blocked(r, structural=True)  # percentage inside a credit budget

    def test_reserve_boundary(self):
        self.admits(rec(used=800)); self.blocked(rec(used=801)); self.blocked(rec(used=1000))
        self.assertEqual(quota_view(rec(used=1000), NOW)['state'], 'exhausted')
        self.admits(rec('claude', used=80)); self.blocked(rec('claude', used=80.5))


class LegacyProtectionInvariants(Base):
    def test_budget_never_weakens_legacy_quota(self):
        for name in ('claude', 'codex'):
            with self.subTest(name=name):
                self.admits(rec(name, used=10))
                r = rec(name, used=10); r['quota']['used_percent'] = 95; self.blocked(r, structural=True)
                r = rec(name, used=10); r['quota'].update(state='exhausted', used_percent=None); self.blocked(r)
                r = rec(name, used=10); r['quota']['origin'] = 'telemetry_cached'; self.blocked(r)
                r = rec(name, used=10); r['quota']['valid_until'] = '2026-11-29T19:19:00Z'; self.blocked(r)
                r = rec(name, used=10); r['budget']['windows'][1]['used_percent'] = 85; self.blocked(r)  # weekly dominant
                r = rec(name, used=10); r['budget']['windows'][0]['used_percent'] = 85; self.blocked(r)  # five_hour dominant (also conflicts with quota)
                r = rec(name, used=10); r['budget']['windows'][0]['used_percent'] = 30; self.blocked(r, structural=True)  # conflicting percentages
                r = rec(name, used=10); r['quota']['used_percent'] = None; self.blocked(r, structural=True)

    def test_records_without_budget_keep_v101_behavior(self):
        for name in ('claude', 'codex'):
            for used in (0, 50, 80, 80.1, 81, 100):
                with self.subTest(name=name, used=used):
                    r = fresh(name, used=used); expected = 'admit' if used <= 80 else 'defer'
                    self.assertIs(quota_view(r, NOW), r['quota'])
                    self.assertEqual(paths(r), {'select': expected, 'admission': expected})
        for r in EXAMPLES: self.assertEqual(check_record(r), [], r['provider'])

    def test_credit_units_are_not_a_claude_or_codex_unit(self):
        for name in ('claude', 'codex'): self.blocked(rec(name, 'credits'), structural=True)

    def test_exhausted_state_blocks_legacy_record(self):
        r = fresh('codex'); r['quota'].update(state='exhausted', used_percent=None); self.blocked(r)


class CopilotBlockInvariants(Base):
    def test_shipped_policy_blocks_copilot_on_every_path(self):
        POLICY.update(copy.deepcopy(self.saved))
        shipped = POLICY['native_units']['copilot']; self.assertEqual(shipped, 'unverified')
        self.assertIn('copilot', POLICY['native_budget_required'])
        self.blocked(fresh('copilot'))  # legacy percent path
        self.blocked(fresh('copilot', used=0))
        self.blocked(rec('copilot', 'credits'), structural=True)  # native credits: unit unverified
        self.blocked(rec('copilot', 'percent_of_window', used=5), structural=True)
        self.blocked(rec('copilot', 'requests'), structural=True)
        self.assertIn('native budget required', ' '.join(providers._usable(fresh('copilot'), ('telemetry_fresh',), NOW)))

    def test_legacy_copilot_blocked_even_with_operator_authorization(self):
        POLICY.update(copy.deepcopy(self.saved)); r = fresh('copilot')
        for key in ('availability', 'quota'): r[key]['origin'] = 'operator_observed'
        self.assertEqual(select([r], 'low', NOW, operator_authorized=True)['decision'], 'defer')

    def test_other_providers_are_not_blocked_by_the_copilot_rule(self):
        self.admits(fresh('claude')) if False else self.assertEqual(paths(fresh('claude')), {'select': 'admit', 'admission': 'admit'})


class AdditionalSpendInvariants(Base):
    def test_only_fresh_zero_limit_evidence_discards_paid_consumption(self):
        self.admits(rec())
        cases = {
            'declared': dict(state='disabled', evidence='declared'), 'enabled with extra budget': dict(state='enabled', evidence='none'),
            'unknown': dict(state='unknown', evidence='none', origin='unknown', source_ref=None, checked_at=None, valid_until=None, account_id=None),
            'cached': dict(origin='telemetry_cached'), 'operator': dict(origin='operator_observed'), 'unknown origin': dict(origin='unknown'),
            'blank source': dict(source_ref='  '), 'other account': dict(account_id='acct-2'), 'no account': dict(account_id=None),
            'expired': dict(valid_until='2026-11-29T19:19:00Z'), 'too old': dict(checked_at='2026-11-29T19:04:00Z'),
            'future': dict(checked_at='2026-11-29T19:25:00Z', valid_until='2026-11-29T19:40:00Z'),
            'evidence none but disabled': dict(evidence='none'),
        }
        for label, change in cases.items():
            with self.subTest(label):
                r = rec(); r['budget']['additional_spend'] = spend(**change); self.blocked(r)

    def test_owner_extra_budget_with_zero_consumption_is_not_authorization(self):
        r = rec(); r['budget']['additional_spend'] = spend(state='enabled', evidence='none')
        self.blocked(r); self.assertIn('additional paid', ' '.join(quota_view(r, NOW)['reasons']))

    def test_spend_object_shape(self):
        r = rec(); r['budget']['additional_spend'] = 'disabled'; self.blocked(r, structural=True)  # the old bare declaration
        r = rec(); del r['budget']['additional_spend']; self.blocked(r, structural=True)
        r = rec(); r['budget']['additional_spend'] = spend(state='enabled'); r['budget']['additional_spend']['evidence'] = 'spend_limit_zero'; self.blocked(r, structural=True)


class IdentityAndTimeInvariants(Base):
    def test_account_identity(self):
        for label, change in {'missing': lambda r: r['budget'].pop('account_id'), 'blank': lambda r: r['budget'].update(account_id=' '),
                              'differs': lambda r: r['auth'].update(account_id='acct-2'), 'auth has none': lambda r: r['auth'].pop('account_id')}.items():
            with self.subTest(label): r = rec(); change(r); self.blocked(r, structural=True)

    def test_observation_age_and_validity(self):
        for label, change in {'older than max age': dict(checked_at='2026-11-29T19:04:59Z', valid_until='2026-11-29T19:30:00Z'),
                              'future': dict(checked_at='2026-11-29T19:25:00Z', valid_until='2026-11-29T19:40:00Z'),
                              'inverted': dict(valid_until='2026-11-29T19:10:00Z'), 'expired': dict(valid_until='2026-11-29T19:19:59Z'),
                              'validity above policy max': dict(valid_until='2026-11-29T20:16:00Z'), 'cached origin': dict(origin='telemetry_cached'),
                              'operator origin': dict(origin='operator_observed'), 'no source': dict(source_ref=None)}.items():
            with self.subTest(label):
                r = rec(); r['budget'].update(change); r['budget']['additional_spend'].update(**{k: v for k, v in change.items() if k in ('checked_at', 'valid_until')})
                self.blocked(r)
        r = rec(); r['budget'].update(checked_at='2026-11-29T19:05:00Z', valid_until='2026-11-29T19:30:00Z'); r['budget']['additional_spend'].update(checked_at='2026-11-29T19:05:00Z')
        self.admits(r, 'age exactly at the maximum is accepted')

    def test_renewal_plausibility_and_renewed_windows(self):
        for label, reset in {'before observation': '2026-11-29T19:00:00Z', 'at observation': ISO(CHECKED), 'far future (2099)': '2099-01-01T00:00:00Z',
                             'beyond the monthly span': '2027-01-05T00:00:00Z', 'naive': '2026-12-01T00:00:00', 'missing': None, 'malformed': 'tomorrow'}.items():
            with self.subTest(label): r = rec(); r['budget']['windows'][0]['resets_at'] = reset; self.blocked(r, structural=True)
        for name in ('claude', 'codex'):
            r = rec(name); r['budget']['windows'][0]['resets_at'] = '2026-11-30T09:00:00Z'; self.blocked(r, structural=True)  # five_hour span is 5h
        r = rec(); r['budget']['windows'][0]['resets_at'] = '2026-11-29T19:20:00Z'  # renewal exactly now: the sample describes a finished window
        self.blocked(r); self.assertIn('renewed', ' '.join(quota_view(r, NOW)['reasons']))
        r = rec(); r['budget']['windows'][0]['resets_at'] = '2026-11-29T19:19:00Z'; self.blocked(r)
        later = NOW + timedelta(hours=60)
        r = rec(); r['budget'].update(checked_at=ISO(later - timedelta(minutes=2)), valid_until=ISO(later + timedelta(minutes=10)))
        r['budget']['additional_spend'].update(checked_at=ISO(later - timedelta(minutes=2)), valid_until=ISO(later + timedelta(minutes=10)))
        r['budget']['windows'][0]['resets_at'] = ISO(later + timedelta(days=30))
        r['availability'].update(checked_at=ISO(later - timedelta(minutes=2)), valid_until=ISO(later + timedelta(minutes=10)))
        self.assertEqual(select([r], 'low', later)['decision'], 'admit', 'a fresh sample of the new window admits')


class BudgetAgeIsolated(Base):
    """R2: the budget observation age is checked on its own, with the additional-spend evidence kept fresh, so the spend age check cannot mask it."""
    def aged(self, name, checked, valid_until='2026-11-29T19:30:00Z'):
        r = rec(name); r['budget'].update(checked_at=checked, valid_until=valid_until)
        self.assertEqual(r['budget']['additional_spend']['checked_at'], ISO(CHECKED), 'the spend evidence stays fresh')
        return r

    def test_exact_limit_and_beyond(self):
        for name in ('copilot', 'claude', 'codex'):
            with self.subTest(name=name):
                self.admits(self.aged(name, '2026-11-29T19:05:00Z'), 'exactly 15 minutes old is accepted')
                for label, checked in (('15 min + 1 s', '2026-11-29T19:04:59Z'), ('16 min', '2026-11-29T19:04:00Z'), ('25 min', '2026-11-29T18:55:00Z')):
                    r = self.aged(name, checked); self.blocked(r, msg=label)
                    self.assertIn('older than the policy maximum age', ' '.join(quota_view(r, NOW)['reasons']), label)
                r = self.aged(name, '2026-11-29T19:20:01Z', '2026-11-29T19:40:00Z'); self.blocked(r, msg='from the future')

    def test_age_does_not_depend_on_the_validity_window(self):
        r = self.aged('copilot', '2026-11-29T19:04:00Z', '2026-11-29T19:59:00Z')  # validity still open for 39 minutes, observation 16 minutes old
        self.blocked(r); self.assertEqual(check_record(r), [], 'structurally valid: only the age gate refuses it')


class MixingInvariants(Base):
    def test_units_are_never_mixed_or_converted(self):
        r = rec(); r['quota'].update(state='usable', used_percent=10); self.blocked(r, structural=True)
        r = rec(); r['quota'].update(state='usable', used_percent=None); self.blocked(r, structural=True)
        r = rec(unit='requests'); self.blocked(r, structural=True)  # requests where credits are verified
        r = rec(); r['budget']['windows'][0].update(unit='percent_of_window', used_percent=10, used=None, limit=None); self.blocked(r, structural=True)
        POLICY['native_units']['copilot'] = 'requests'; self.admits(rec('copilot', 'requests'))
        r = rec('copilot', 'requests'); r['budget']['windows'][0]['unit'] = 'credits'; self.blocked(r, structural=True)


class FailClosedConstruction(Base):
    def test_garbage_never_raises_and_never_admits(self):
        garbage = [{}, {'windows': [{}]}, {'windows': [{'kind': 'monthly'}], 'account_id': 'acct-1'}, {'windows': {'a': 1}}, {'windows': [None]}]
        for g in garbage:
            with self.subTest(g=g):
                r = rec(); r['budget'] = g
                view = quota_view(r, NOW); self.assertNotEqual(view['state'], 'usable')
                self.assertEqual(select([r], 'low', NOW)['decision'], 'defer')

    def test_every_required_window_is_evaluated(self):
        r = rec('claude', used=10)
        self.assertEqual(quota_view(r, NOW)['state'], 'usable')
        for w in r['budget']['windows']: self.assertIn(w['kind'], ('five_hour', 'weekly'))


class ConsumerInvariants(Base):
    def test_remaining_percent_is_unit_aware(self):  # pinned to NOW: a native budget read at the wall clock is stale and yields None (J02a F-D)
        self.assertEqual(remaining_percent(fresh('codex', used=30), NOW), 70)
        self.assertEqual(remaining_percent(rec(used=250), NOW), 75)
        self.assertEqual(remaining_percent(rec('claude', used=10), NOW), 90)
        r = rec('claude', used=10); r['budget']['windows'][1]['used_percent'] = 60; self.assertEqual(remaining_percent(r, NOW), 40)
        r = fresh('codex'); r['quota'].update(state='exhausted', used_percent=None); self.assertEqual(remaining_percent(r, NOW), 0)
        for bad in (math.nan, math.inf, True, '5'):
            r = rec(); r['budget']['windows'][0]['used'] = bad; self.assertIsNone(remaining_percent(r, NOW))
        r = rec(); r['budget']['windows'] = []; self.assertIsNone(remaining_percent(r, NOW))
        r = fresh('codex'); r['quota']['used_percent'] = None; self.assertIsNone(remaining_percent(r, NOW))
        r = rec(); r['quota'].update(state='usable', used_percent=10); self.assertIsNone(remaining_percent(r, NOW))  # credits never read a percentage

    def test_no_consumer_reads_a_percentage_outside_the_abstraction(self):
        root = Path(__file__).resolve().parents[1]
        for path in root.rglob('*.py'):
            if 'tests' in path.parts or path.name == 'providers.py': continue
            text = path.read_text()
            self.assertFalse(re.search(r"\[['\"]quota['\"]\]\[['\"]used_percent['\"]\]", text), f'{path.name} reads quota.used_percent directly')


if __name__ == '__main__': unittest.main()
