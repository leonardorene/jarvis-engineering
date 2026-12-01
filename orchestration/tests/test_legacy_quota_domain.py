"""R3: the legacy percent quota (Claude, Codex) accepts only a finite number inside 0..100. Reproduced on the v1.0.1 baseline, where NaN admitted."""
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import providers
from providers import check_record, select
from test_providers import fresh
from test_native_budget import paths

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)


class LegacyQuotaDomain(unittest.TestCase):
    def test_invalid_values_are_rejected_on_every_path(self):
        for name in ('claude', 'codex'):
            for value in (math.nan, math.inf, -math.inf, -1, -0.01, 100.01, 101, 1e308, True, False, '5', [1], {}):
                with self.subTest(name=name, value=repr(value)):
                    r = fresh(name); r['quota']['used_percent'] = value
                    self.assertTrue(check_record(r)); self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'})

    def test_gate_does_not_rely_on_check_record(self):
        r = fresh('codex'); r['quota']['used_percent'] = math.nan
        self.assertTrue(providers._usable(r, ('telemetry_fresh',), NOW))  # the gate itself refuses a non-finite percentage

    def test_valid_behavior_is_preserved(self):
        for name in ('claude', 'codex'):
            for used, expected in ((0, 'admit'), (0.5, 'admit'), (50, 'admit'), (80, 'admit'), (80.01, 'defer'), (81, 'defer'), (100, 'defer')):
                with self.subTest(name=name, used=used):
                    r = fresh(name, used=used); self.assertEqual(check_record(r), []); self.assertEqual(paths(r), {'select': expected, 'admission': expected})
        r = fresh('claude'); r['quota'].update(state='exhausted', used_percent=None); self.assertEqual(check_record(r), []); self.assertEqual(paths(r)['select'], 'defer')
        r = fresh('claude'); r['quota'].update(state='unknown', used_percent=None, origin='unknown', source_ref=None, checked_at=None, valid_until=None)
        self.assertEqual(paths(r)['select'], 'defer')


if __name__ == '__main__': unittest.main()
