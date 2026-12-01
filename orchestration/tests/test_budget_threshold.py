"""J02a G-BI2: stop threshold = cap - closing_reserve - jump_margin, viability verdict and in-flight stop decisions (pure, no I/O)."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import efficiency
from efficiency import budget_check, budget_threshold


class ThresholdTests(unittest.TestCase):
    def test_real_case_is_not_viable(self):
        p = budget_threshold(3, 1, {'five_hour': [26, 28]})
        self.assertEqual((p['viable'], p['jump_margin'], p['threshold']), (False, 2, 0))
        self.assertEqual(p['reason'], 'no measurable headroom'); self.assertEqual(p['mode'], 'closing_only')

    def test_observed_sequences(self):
        for samples in ({'five_hour': [26, 28]}, {'five_hour': [3, 5, 7]}, {'five_hour': [2, 4]}, {'five_hour': [3, 5], 'weekly': [50, 51]}):
            p = budget_threshold(3, 1, samples)
            self.assertFalse(p['viable'], samples); self.assertEqual(p['jump_margin'], 2, samples)

    def test_default_margin_with_fewer_than_two_samples(self):
        for samples in (None, {}, {'five_hour': [26]}, {'five_hour': [], 'weekly': [40]}):
            self.assertEqual(budget_threshold(6, 1, samples)['jump_margin'], efficiency.DEFAULT_JUMP_MARGIN, samples)
        self.assertEqual(efficiency.DEFAULT_JUMP_MARGIN, 2)

    def test_largest_positive_delta_per_window(self):
        p = budget_threshold(10, 1, {'five_hour': [1, 2, 6, 7], 'weekly': [30, 20, 23]})  # reset 30->20 is not a jump
        self.assertEqual(budget_threshold(10, 1, {'five_hour': [30, 20]})['jump_margin'], 2)  # only a reset observed: default margin
        self.assertEqual(p['jump_margin'], 4); self.assertEqual(p['threshold'], 5); self.assertTrue(p['viable'])

    def test_boundary_exactly_at_threshold(self):
        self.assertFalse(budget_threshold(3, 1, None)['viable'])       # cap == reserve + margin: zero headroom
        p = budget_threshold(4, 1, None)
        self.assertTrue(p['viable']); self.assertEqual(p['threshold'], 1); self.assertEqual(p['mode'], 'work')

    def test_invalid_input_fails_closed(self):
        for args in ((float('nan'), 1), (10, float('inf')), (-1, 0), (10, -1), ('10', 1), (True, 1), (10, 1, {'five_hour': [1, float('nan')]}),
                     (10, 1, {'five_hour': [1, 101]}), (10, 1, {'five_hour': [-1, 2]}), (10, 1, {'five_hour': 'x'}), (10, 1, [1, 2]), (10, 1, None, -1)):
            p = budget_threshold(*args)
            self.assertEqual((p['viable'], p['mode'], p['reason']), (False, 'closing_only', 'invalid input'), args)


class CheckTests(unittest.TestCase):
    plan = staticmethod(lambda: budget_threshold(8, 1, {'five_hour': [10, 12]}))  # margin 2, threshold 5

    def test_continue_below_threshold(self):
        self.assertEqual(budget_check(self.plan(), [{'five_hour': 10, 'weekly': 40}, {'five_hour': 12, 'weekly': 41}, {'five_hour': 14, 'weekly': 42}])['decision'], 'continue')

    def test_stop_exactly_at_threshold_and_cap(self):
        r = budget_check(self.plan(), [{'five_hour': 10, 'weekly': 40}, {'five_hour': 12, 'weekly': 41}, {'five_hour': 14, 'weekly': 42}, {'five_hour': 15, 'weekly': 42}])
        self.assertEqual((r['decision'], r['spent']), ('close', 5))
        r = budget_check(self.plan(), [{'five_hour': 10, 'weekly': 40}, {'five_hour': 12, 'weekly': 41}, {'five_hour': 14, 'weekly': 42}, {'five_hour': 14, 'weekly': 42}])
        self.assertEqual(r['decision'], 'continue')

    def test_reset_defers(self):
        r = budget_check(self.plan(), [{'five_hour': 30, 'weekly': 40}, {'five_hour': 1, 'weekly': 40}])
        self.assertEqual(r['decision'], 'defer'); self.assertIn('reset', r['reason'])

    def test_sudden_jump_closes(self):
        r = budget_check(self.plan(), [{'five_hour': 10, 'weekly': 40}, {'five_hour': 13, 'weekly': 40}])
        self.assertEqual(r['decision'], 'close'); self.assertIn('jump', r['reason'])

    def test_dominant_weekly_defers(self):
        r = budget_check(self.plan(), [{'five_hour': 10, 'weekly': 77}, {'five_hour': 11, 'weekly': 78}])  # weekly headroom 2 < 4 left
        self.assertEqual(r['decision'], 'defer'); self.assertIn('weekly', r['reason'])

    def test_account_reserve_reached_closes(self):
        r = budget_check(self.plan(), [{'five_hour': 78, 'weekly': 10}, {'five_hour': 80, 'weekly': 10}])
        self.assertEqual(r['decision'], 'close')

    def test_not_viable_plan_closes(self):
        self.assertEqual(budget_check(budget_threshold(3, 1, None), [{'five_hour': 1, 'weekly': 1}])['decision'], 'close')

    def test_incomplete_or_invalid_reading_defers(self):
        for readings in ([], [{'five_hour': 1}], [{'five_hour': 1, 'weekly': None}], [{'five_hour': 1, 'weekly': 2}, {'five_hour': 'x', 'weekly': 2}], 'x'):
            self.assertEqual(budget_check(self.plan(), readings)['decision'], 'defer', readings)
        self.assertEqual(budget_check(None, [{'five_hour': 1, 'weekly': 1}])['decision'], 'close')

    def test_plan_marked_not_viable_closes_even_with_room(self):
        plan = {**self.plan(), 'viable': False}
        self.assertEqual(budget_check(plan, [{'five_hour': 10, 'weekly': 40}, {'five_hour': 11, 'weekly': 40}])['decision'], 'close')
        for k in ('threshold', 'jump_margin', 'cap'):
            self.assertEqual(budget_check({**self.plan(), k: None}, [{'five_hour': 10, 'weekly': 40}])['decision'], 'close', k)


if __name__ == '__main__': unittest.main()
