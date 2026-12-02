"""Owner's global weekly percentage policy; shorter and native-unit limits stay independent."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from providers import POLICY, weekly_budget_decision, quota_view, select
from efficiency import budget_check, budget_threshold, plan_budget, project_quota
from test_native_budget import NOW, adm, rec


class WeeklyPolicyTests(unittest.TestCase):
    def test_boundaries_and_complete_increment(self):
        self.assertEqual((POLICY['reserve_percent'], POLICY['short_window_reserve_percent']), (5, 20))
        for used, mode in ((79.9, 'normal'), (80, 'economy'), (89.9, 'economy'), (90, 'bounded')):
            self.assertEqual(weekly_budget_decision(used)['mode'], mode)
        self.assertEqual(weekly_budget_decision(90)['decision'], 'defer')
        self.assertEqual(weekly_budget_decision(90, 2, 1, 1, 1)['decision'], 'admit')
        self.assertEqual(weekly_budget_decision(90.1, 2, 1, 1, 1)['decision'], 'defer')
        self.assertEqual(weekly_budget_decision(95)['decision'], 'suspend')
        self.assertEqual(weekly_budget_decision(50, suspended=True)['decision'], 'suspend')
        self.assertEqual(weekly_budget_decision(90, 1, None, 1)['decision'], 'defer')

    def test_native_weekly_and_short_window_independent(self):
        for weekly, decision in ((80, 'admit'), (85, 'admit'), (89.9, 'admit'), (90, 'defer'), (95, 'defer')):
            r = rec('claude', used=10)
            r['budget']['windows'][1]['used_percent'] = weekly
            self.assertEqual(select([r], 'low', NOW)['decision'], decision, weekly)
            self.assertEqual(adm(r), decision, weekly)
        r = rec('claude', used=80.1)
        self.assertEqual(select([r], 'low', NOW)['decision'], 'defer')
        r = rec('claude', used=80)
        r['budget']['windows'][1]['used_percent'] = 85
        self.assertEqual(select([r], 'low', NOW)['decision'], 'admit')

    def test_planner_and_inflight_reserves(self):
        self.assertTrue(plan_budget('low', 5, window='weekly')['admit'])
        self.assertFalse(plan_budget('low', 4.9, window='weekly')['admit'])
        self.assertFalse(plan_budget('low', 19.9)['admit'])
        plan = budget_threshold(6, 1)
        self.assertEqual(budget_check(plan, [{'five_hour': 10, 'weekly': 92}, {'five_hour': 10, 'weekly': 92}])['decision'], 'continue')
        self.assertEqual(budget_check(plan, [{'five_hour': 10, 'weekly': 92.1}, {'five_hour': 10, 'weekly': 92.1}])['decision'], 'close')
        p = project_quota([(0, 80), (3600, 85), (7200, 90)], window='weekly')
        self.assertEqual(p['seconds_to_reserve'], 3600)


if __name__ == '__main__': unittest.main()
