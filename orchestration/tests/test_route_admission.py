import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import e2e
import jarvis
import providers
from test_providers import fresh
from validate import validate

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        analysis = e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)
        issue = analysis['prioritization']['ranking'][0]['id']
        self.mission = copy.deepcopy(analysis['missions'][issue]['mission'])
        self.mission['complexity']['level'] = 'low'
        self.records = [fresh('a'), fresh('b', tier='medium')]
        stamp = {'source_ref': 'fixture', 'checked_at': '2026-11-29T19:15:00Z', 'valid_until': '2026-11-29T19:30:00Z'}
        self.context = {'version': '1.0', 'task_id': self.mission['mission_id'], 'mission_digest': providers.mission_digest(self.mission),
                        'required_capabilities': ['code_edit'], 'ownership': {**stamp, 'claims': []},
                        'candidates': [{**stamp, 'provider': r['provider'], 'model': r['models'][0]['model'], 'agent': r['provider'],
                                        'capabilities': {'code_edit': True}, 'workspace': {'authorized': True, 'permissions': ['read', 'write'], 'scopes': self.mission['scope'], 'worktree': '/wt/' + r['provider']}}
                                       for r in self.records]}

    def run_route(self):
        return providers.admission(self.records, self.mission, self.context, NOW)

    def test_valid_and_tier_fallback(self):
        result = self.run_route()
        self.assertEqual(result['candidate']['provider'], 'a')
        self.assertEqual(validate('route', result['route'], NOW), [])
        self.context['candidates'][0]['capabilities']['code_edit'] = None
        self.assertEqual(self.run_route()['candidate']['provider'], 'b')

    def test_missing_context_and_binding(self):
        self.assertEqual(jarvis.route(self.records)['decision'], 'defer')
        self.context['task_id'] = 'other'
        self.assertEqual(self.run_route()['decision'], 'defer')
        self.context['task_id'] = self.mission['mission_id']
        self.mission['objective'] += ' changed'
        self.assertEqual(self.run_route()['decision'], 'defer')

    def test_stale_quota_capability_workspace_and_conflict(self):
        for change in ('future', 'expired', 'cached', 'reserve', 'unknown', 'workspace', 'claim'):
            with self.subTest(change=change):
                self.setUp()
                self.records = self.records[:1]
                if change == 'future': self.records[0]['availability']['checked_at'] = '2026-11-29T19:25:00Z'
                if change == 'expired': self.records[0]['quota']['valid_until'] = '2026-11-29T19:19:00Z'
                if change == 'cached': self.records[0]['quota']['origin'] = 'telemetry_cached'
                if change == 'reserve': self.records[0]['quota']['used_percent'] = 81
                if change == 'unknown': self.context['candidates'][0]['capabilities']['code_edit'] = None
                if change == 'workspace': self.context['candidates'][0]['workspace']['authorized'] = False
                if change == 'claim': self.context['ownership']['claims'] = [{'agent': 'other', 'scope': self.mission['scope'][0]}]
                self.assertEqual(self.run_route()['decision'], 'defer')

    def test_complexity_comes_from_mission(self):
        self.mission['complexity']['level'] = 'medium'
        self.context['mission_digest'] = providers.mission_digest(self.mission)
        self.assertEqual(self.run_route()['candidate']['provider'], 'b')


if __name__ == '__main__':
    unittest.main()
