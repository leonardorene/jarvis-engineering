"""J02a G-BI3: late telemetry. A reading carrying the provider sample instant (`sampled_at`) is aged from it, not from the fetch instant
(`checked_at`), on every path (select, admission, provider_modes, remaining_percent) through `quota_view`. Legacy readings without
`sampled_at` keep the v1.0.1 decisions exactly (differential check against the J01 baseline module)."""
import copy
import importlib.util
import subprocess
import sys
import types
from datetime import timedelta
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import providers
from providers import provider_modes, quota_view, remaining_percent, select
from test_providers import fresh, EXAMPLES
from test_native_budget import Base, NOW, adm, rec

BASELINE_COMMIT = '6eb6558'
LIMIT = providers.POLICY['observation_max_age_seconds']
ISO = lambda t: t.strftime('%Y-%m-%dT%H:%M:%SZ')
AT_LIMIT = ISO(NOW - timedelta(seconds=LIMIT))             # 19:05:00, exactly the policy age
PAST_LIMIT = ISO(NOW - timedelta(seconds=LIMIT + 1))       # 19:04:59
INVALID = {'future': ISO(NOW + timedelta(seconds=60)), 'naive': '2026-11-29T19:10:00', 'non-string': 1764443400, 'null': None,
           'malformed': 'yesterday', 'after checked_at': '2026-11-29T19:16:00Z'}


def legacy(sampled=None, **kw):
    r = fresh('claude', **kw)
    if sampled is not None: r['quota']['sampled_at'] = sampled
    return r


def decisions(r, now=NOW):
    return {'select': select([r], 'low', now)['decision'], 'admission': adm(r, now),
            'modes_auto': len(provider_modes([r], now)[1]), 'remaining': remaining_percent(r, now)}


class SampledAtLegacy(unittest.TestCase):
    def test_fresh_sample_admits_on_every_path(self):
        for s in ('2026-11-29T19:14:00Z', AT_LIMIT):
            d = decisions(legacy(s))
            self.assertEqual(d, {'select': 'admit', 'admission': 'admit', 'modes_auto': 1, 'remaining': 90}, s)

    def test_sample_past_age_limit_defers_on_every_path(self):
        r = legacy(PAST_LIMIT)
        self.assertEqual(decisions(r), {'select': 'defer', 'admission': 'defer', 'modes_auto': 0, 'remaining': None})
        why = ' '.join(select([r], 'low', NOW)['excluded']['claude'])
        self.assertIn('provider sample', why); self.assertNotIn('record invalid', why)

    def test_re_presented_cache_does_not_renew_freshness(self):
        old = legacy('2026-11-29T19:00:00Z')  # first fetch at 19:00, then re-presented with newer fetch instants
        for checked, until in (('2026-11-29T19:15:00Z', '2026-11-29T19:30:00Z'), ('2026-11-29T19:19:59Z', '2026-11-29T19:34:00Z')):
            r = copy.deepcopy(old); r['quota'].update(checked_at=checked, valid_until=until)
            self.assertEqual(decisions(r)['select'], 'defer', checked); self.assertEqual(decisions(r)['admission'], 'defer', checked)
            self.assertEqual(decisions(r)['modes_auto'], 0, checked); self.assertIsNone(decisions(r)['remaining'], checked)

    def test_invalid_sampled_at_fails_closed_on_every_path(self):
        for label, s in INVALID.items():
            r = fresh('claude'); r['quota']['sampled_at'] = s
            self.assertEqual(decisions(r), {'select': 'defer', 'admission': 'defer', 'modes_auto': 0, 'remaining': None}, label)
            self.assertNotEqual(quota_view(r, NOW).get('state'), 'usable', label)

    def test_sample_reasons_reported_by_quota_view(self):
        r = fresh('claude'); self.assertIs(quota_view(r, NOW), r['quota'])  # legacy without sampled_at: untouched object
        v = quota_view(legacy(PAST_LIMIT), NOW)
        self.assertNotEqual(v['state'], 'usable'); self.assertTrue(any('provider sample' in x for x in v['reasons']))


class SampleProblemsUnit(unittest.TestCase):
    """Each guard of `sample_problems` in isolation (other guards and check_record would otherwise mask it)."""
    def test_each_guard_alone(self):
        sp = providers.sample_problems
        self.assertEqual(sp({'checked_at': ISO(NOW)}, NOW), [])
        self.assertEqual(sp({'sampled_at': AT_LIMIT, 'checked_at': AT_LIMIT}, NOW), [])
        self.assertTrue(any('future' in x for x in sp({'sampled_at': ISO(NOW + timedelta(seconds=60)), 'checked_at': ISO(NOW + timedelta(seconds=120))}, NOW)))
        self.assertTrue(any('fetch instant' in x for x in sp({'sampled_at': ISO(NOW)}, NOW)))  # checked_at missing
        self.assertTrue(any('fetch instant' in x for x in sp({'sampled_at': ISO(NOW), 'checked_at': None}, NOW)))
        self.assertTrue(any('fetch instant' in x for x in sp({'sampled_at': ISO(NOW - timedelta(seconds=10)), 'checked_at': ISO(NOW - timedelta(seconds=20))}, NOW)))

    def test_future_sample_with_future_fetch_defers_on_select(self):
        r = legacy(ISO(NOW + timedelta(seconds=60))); r['quota'].update(checked_at=ISO(NOW + timedelta(seconds=120)))
        self.assertEqual(select([r], 'low', NOW)['decision'], 'defer'); self.assertIsNone(remaining_percent(r, NOW))


class SampledAtNative(Base):
    def test_budget_sampled_at_is_binding(self):
        r = rec('claude'); r['budget']['sampled_at'] = AT_LIMIT
        self.assertEqual(decisions(r)['select'], 'admit'); self.assertEqual(decisions(r)['admission'], 'admit')
        for label, s in {'stale': PAST_LIMIT, **INVALID}.items():
            r = rec('claude'); r['budget']['sampled_at'] = s
            self.assertEqual(decisions(r), {'select': 'defer', 'admission': 'defer', 'modes_auto': 0, 'remaining': None}, label)

    def test_remaining_percent_none_for_any_native_staleness(self):  # F-D
        later = NOW + timedelta(minutes=15)  # budget checked 19:15, now 19:35: older than the policy age, no sampled_at
        self.assertIsNone(remaining_percent(rec('claude'), later)); self.assertIsNone(remaining_percent(rec('copilot'), later))
        r = rec('claude'); r['budget']['windows'][0]['resets_at'] = '2026-11-29T19:19:00Z'
        self.assertIsNone(remaining_percent(r, NOW))  # renewed window
        r = rec('copilot'); r['budget']['additional_spend']['state'] = 'unknown'; r['budget']['additional_spend']['evidence'] = 'none'
        self.assertIsNone(remaining_percent(r, NOW))
        self.assertEqual(remaining_percent(rec('claude'), NOW), 90)               # positive control
        self.assertEqual(remaining_percent(rec('claude', used=85), NOW), 15)      # inside the reserve stays a number (plan_budget refuses it)
        self.assertEqual(remaining_percent(rec('claude', used=100), NOW), 0)

    def test_quota_sampled_at_binds_native_percent_record(self):
        r = rec('claude'); r['quota']['sampled_at'] = PAST_LIMIT
        self.assertEqual(decisions(r), {'select': 'defer', 'admission': 'defer', 'modes_auto': 0, 'remaining': None})
        r = rec('claude'); r['quota']['sampled_at'] = AT_LIMIT
        self.assertEqual(decisions(r)['select'], 'admit')


def _baseline():
    try: src = subprocess.run(['git', 'show', f'{BASELINE_COMMIT}:orchestration/providers.py'], cwd=HERE, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError): return None
    mod = types.ModuleType('providers_baseline'); mod.__file__ = str(HERE / 'providers_baseline.py')
    exec(compile(src, 'providers_baseline', 'exec'), mod.__dict__)
    mod.POLICY = dict(providers.POLICY, reserve_percent=providers.POLICY['short_window_reserve_percent'])
    return mod


class LegacyDifferential(unittest.TestCase):
    """Records without sampled_at: identical decisions to the J01 baseline on select, provider_modes, remaining_percent and quota_view."""
    def test_decisions_match_baseline(self):
        base = _baseline()
        if base is None: self.skipTest('baseline commit not reachable')
        cases = [copy.deepcopy(r) for r in EXAMPLES if 'budget' not in r] if isinstance(EXAMPLES, list) else []
        for used in (0, 10, 79, 80, 81, 100):
            cases.append(fresh('claude', used=used)); cases.append(fresh('codex', used=used))
        for name, mut in (('stale', lambda r: r['quota'].update(checked_at='2026-11-29T18:00:00Z', valid_until='2026-11-29T18:10:00Z')),
                          ('cached', lambda r: r['quota'].update(origin='telemetry_cached')), ('exhausted', lambda r: r['quota'].update(state='exhausted', used_percent=None)),
                          ('operator', lambda r: r['quota'].update(origin='operator_observed')), ('unknown', lambda r: r['quota'].update(state='unknown', origin='unknown', used_percent=None))):
            r = fresh('claude'); mut(r); cases.append(r)
        # Native weekly policy intentionally differs from this historical J01 baseline.
        self.assertGreater(len(cases), 15)
        for now in (NOW, NOW + timedelta(seconds=LIMIT), NOW + timedelta(hours=2)):
            for r in cases:
                label = (r['provider'], r['quota'], now)
                self.assertEqual(select([r], 'low', now), base.select([copy.deepcopy(r)], 'low', now), label)
                if 'budget' not in r:  # native records intentionally changed by J02a F-D (stale budget -> None)
                    self.assertEqual(remaining_percent(r, now), base.remaining_percent(copy.deepcopy(r), now), label)
                self.assertEqual(quota_view(r, now), base.quota_view(copy.deepcopy(r), now), label)
            self.assertEqual(provider_modes(cases, now)[0], base.provider_modes(copy.deepcopy(cases), now)[0])
            for c in ('low', 'medium', 'high'):
                self.assertEqual(select(cases, c, now), base.select(copy.deepcopy(cases), c, now))


if __name__ == '__main__': unittest.main()
