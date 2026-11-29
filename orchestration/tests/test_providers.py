import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from providers import check_record, provider_modes, select

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)
EXAMPLES = json.loads((Path(__file__).resolve().parents[1] / 'examples/providers-2026-11-29.json').read_text())


def fresh(name, tier='low', used=10):
    s = lambda **k: {'origin': 'telemetry_fresh', 'source_ref': 'traycer', 'checked_at': '2026-11-29T19:15:00Z', 'valid_until': '2026-11-29T19:30:00Z', **k}
    return {'contract_version': '1.0', 'provider': name,
            'auth': {'state': 'authenticated', 'origin': 'telemetry_fresh', 'source_ref': 'traycer', 'checked_at': '2026-11-29T19:15:00Z'},
            'availability': s(state='usable'), 'quota': s(state='usable', used_percent=used),
            'routing': {'auto_enabled': True, 'reason': 'test'},
            'models': [{'model': name + '-m', 'reasoning': ['low', 'medium', 'high'], 'tier': tier}]}


class ProviderTests(unittest.TestCase):
    def test_examples_are_valid(self):
        for r in EXAMPLES: self.assertEqual(check_record(r), [], r['provider'])

    def test_unknown_origin_cannot_assert(self):
        r = fresh('a'); r['quota'].update(origin='unknown'); self.assertTrue(check_record(r))

    def test_observed_state_conservation_needs_operator_authorization(self):
        self.assertEqual(provider_modes(EXAMPLES, NOW)[0], 'conservation')
        denied = select(EXAMPLES, 'low', NOW)
        self.assertEqual((denied['decision'], denied['candidate']), ('defer', None))
        ok = select(EXAMPLES, 'low', NOW, operator_authorized=True)
        self.assertEqual(ok['candidate']['provider'], 'copilot')
        self.assertEqual(ok['candidate']['model'], 'claude-haiku-5.5')
        self.assertIn('antigravity', ok['excluded'])

    def test_expired_or_open_ended_manual_observation_is_not_trusted(self):
        late = datetime(2026, 11, 30, 0, 30, tzinfo=timezone.utc)
        self.assertEqual(provider_modes(EXAMPLES, late)[0], 'suspended')
        open_ended = copy.deepcopy(EXAMPLES); open_ended[0]['quota']['valid_until'] = None
        self.assertTrue(check_record(open_ended[0]))
        self.assertEqual(provider_modes(open_ended, NOW)[0], 'suspended')

    def test_antigravity_never_auto_even_with_fresh_telemetry(self):
        r = fresh('antigravity', 'high'); r['routing']['auto_enabled'] = False
        self.assertEqual(select([r], 'high', NOW, operator_authorized=True)['decision'], 'defer')

    def test_modes(self):
        self.assertEqual(provider_modes([fresh('a'), fresh('b')], NOW)[0], 'normal')
        self.assertEqual(provider_modes([fresh('a'), fresh('b', used=90)], NOW)[0], 'degraded')
        self.assertEqual(provider_modes([fresh('a')], NOW, suspended=True)[0], 'suspended')
        self.assertEqual(provider_modes([fresh('a', used=100)], NOW)[0], 'suspended')

    def test_stale_telemetry_is_downgraded_and_reserve_enforced(self):
        late = datetime(2026, 11, 29, 20, 0, tzinfo=timezone.utc)
        self.assertEqual(provider_modes([fresh('a')], late)[0], 'suspended')
        self.assertEqual(provider_modes([fresh('a', used=81)], NOW)[0], 'suspended')
        self.assertEqual(provider_modes([fresh('a', used=80)], NOW)[0], 'degraded')

    def test_lowest_sufficient_model_and_determinism(self):
        recs = [fresh('b', 'medium'), fresh('a', 'high'), fresh('c', 'low')]
        self.assertEqual(select(recs, 'low', NOW)['candidate']['provider'], 'c')
        self.assertEqual(select(recs, 'medium', NOW)['candidate']['provider'], 'b')
        self.assertEqual(select(recs, 'high', NOW)['candidate'], {'provider': 'a', 'model': 'a-m', 'reasoning': 'high'})
        self.assertEqual(select(recs, 'low', NOW), select(list(reversed(recs)), 'low', NOW))


if __name__ == '__main__': unittest.main()
