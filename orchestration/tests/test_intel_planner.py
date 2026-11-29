import copy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from intel_helpers import *
from intel import planner
from validate import validate

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)


def run(mutate_ctx=None, registry_=None, now=NOW, **kw):
    ctx = context()
    if mutate_ctx: mutate_ctx(ctx)
    return pipeline.analyze(snapshot(), ctx, registry_ if registry_ is not None else registry(), now, **kw)


class PlannerTests(unittest.TestCase):
    def test_only_ready_issues_get_missions(self):
        self.assertEqual(sorted(run()['missions']), ['SNL-10', 'SNL-3', 'SNL-8'])

    def test_mission_contract_is_valid_and_complete(self):
        m = run()['missions']['SNL-3']['mission']
        self.assertEqual(validate('mission', m), [])
        self.assertEqual(m['state'], 'proposed'); self.assertEqual(m['objective'], 'Booking reschedule API contract')
        self.assertEqual(m['scope'], ['backend/core/booking']); self.assertEqual(len(m['acceptance_criteria']), 2)
        self.assertEqual(m['dependencies']['explicit'], ['SNL-1'])
        self.assertEqual({r['kind'] for r in m['source_refs']}, {'issue', 'spec'})
        self.assertEqual([r['role'] for r in m['roles']], ['coordinator', 'executor', 'reviewer'])
        self.assertEqual(m['roles'][2]['independent_of'], 'executor')
        self.assertTrue(m['resilience']['checkpoint_required'] and m['resilience']['isolated_worktree_required'])
        self.assertEqual(m['resilience']['ownership_claims'][0]['scope'], 'backend/core/booking')

    def test_steps_cover_every_gate_in_order_and_end_with_handoff(self):
        m = run()['missions']['SNL-3']['mission']
        gates = [s['gate'] for s in m['steps'] if s['gate']]
        self.assertEqual(gates, [g for g in planner.GATE_ORDER if g in m['quality_gates']['gates']])
        self.assertIn('handoff', m['steps'][-1]['title']); self.assertEqual(len({s['id'] for s in m['steps']}), len(m['steps']))

    def test_hypotheses_are_listed_as_such_never_as_dependencies(self):
        m = run()['missions']['SNL-10']['mission']
        self.assertEqual(m['dependencies']['explicit'], [])
        self.assertEqual([(h['id'], h['kind']) for h in m['dependencies']['hypotheses']], [('SNL-3', 'hypothesis')])

    def test_context_budget_reuses_economy_policy(self):
        m = run()['missions']['SNL-10']['mission']; low = run()['missions']['SNL-10']['mission']
        self.assertIn('--budget 500', m['context_budget']['bootstrap']); self.assertEqual(len(m['context_budget']['search_stages']), 3)

    def test_economy_policy_cost_reserve_and_rules(self):
        e = run()['missions']['SNL-3']['mission']['economy_policy']
        self.assertEqual((e['additional_cost_brl'], e['reserve_percent']), (0, 20)); self.assertTrue(any('lowest sufficient' in r for r in e['rules']))

    def test_provider_selection_is_deterministic_and_never_antigravity(self):
        sel = run()['missions']['SNL-3']['mission']['economy_policy']['provider_selection']
        self.assertNotEqual((sel.get('candidate') or {}).get('provider'), 'antigravity')
        reg = registry()
        for r in reg: r['routing']['auto_enabled'] = r['provider'] == 'antigravity'
        for r in reg:
            if r['provider'] == 'antigravity':  # make Antigravity otherwise perfectly healthy
                r['routing']['auto_enabled'] = False
                for k in ('availability', 'quota'):
                    r[k].update(state='usable', origin='telemetry_fresh', source_ref='t', checked_at='2026-11-29T19:15:00Z', valid_until='2026-11-29T19:30:00Z')
                r['quota']['used_percent'] = 1
        sel = run(registry_=reg)['missions']['SNL-3']['mission']['economy_policy']['provider_selection']
        self.assertEqual(sel['decision'], 'defer'); self.assertIsNone(sel['candidate'])

    def test_missing_registry_defers_provider_not_mission(self):
        res = pipeline.analyze(snapshot(), context(), None, NOW)
        sel = res['missions']['SNL-3']['mission']['economy_policy']['provider_selection']
        self.assertEqual((sel['decision'], sel['candidate']), ('defer', None))

    def test_reserve_blocks_selection(self):
        reg = registry()
        for r in reg:
            r['quota'].update(used_percent=85.0) if r['quota']['state'] == 'usable' else None
        sel = run(registry_=reg)['missions']['SNL-3']['mission']['economy_policy']['provider_selection']
        self.assertEqual(sel['decision'], 'defer')

    def test_invalid_registry_defers(self):
        sel = run(registry_=[{'provider': 'x'}])['missions']['SNL-3']['mission']['economy_policy']['provider_selection']
        self.assertEqual(sel['decision'], 'defer'); self.assertIn('invalid provider registry', sel['why'])

    def test_economy_never_removes_required_gates(self):
        ok = run()['missions']['SNL-3']['mission']['quality_gates']['gates']
        reg = registry()
        for r in reg: r['quota'].update(state='exhausted', used_percent=100)
        starved = run(registry_=reg)['missions']['SNL-3']['mission']
        self.assertEqual(starved['quality_gates']['gates'], ok); self.assertIn('independent_review', starved['quality_gates']['gates'])
        self.assertEqual(len(starved['acceptance_criteria']), 2)

    def test_not_ready_issue_is_refused_with_reasons(self):
        issues = snapshot()['issues']; ib = {i['id']: i for i in issues}
        rep = graph.analyze(issues)
        res = pipeline.analyze(snapshot(), context(), registry(), NOW)
        self.assertNotIn('SNL-4', res['missions'])
        rec = next(r for r in res['readiness'] if r['id'] == 'SNL-4')
        out = planner.plan_mission(ib['SNL-4'], rec, res['assessments']['SNL-4'], rep)
        self.assertIsNone(out['mission']); self.assertTrue(any('dependency_open' in r for r in out['refused']))

    def test_unknown_complexity_is_refused_not_guessed(self):
        issues = snapshot()['issues']; ib = {i['id']: i for i in issues}
        a = copy.deepcopy(pipeline.analyze(snapshot(), context(), None)['assessments']['SNL-10'])
        a['complexity'] = {'level': 'unknown', 'signals': ['none']}
        out = planner.plan_mission(ib['SNL-10'], {'id': 'SNL-10', 'status': 'ready', 'reasons': []}, a, graph.analyze(issues))
        self.assertIsNone(out['mission']); self.assertTrue(out['refused'][0].startswith('complexity unknown'))

    def test_mission_is_a_proposal_without_start_fields(self):
        m = run()['missions']['SNL-3']['mission']
        self.assertTrue({'started_at', 'assignee', 'agent'}.isdisjoint(m))
        bad = dict(m, state='running'); self.assertTrue(validate('mission', bad))
        bad = dict(m); bad['economy_policy'] = dict(m['economy_policy'], additional_cost_brl=5); self.assertTrue(validate('mission', bad))

    def test_planner_is_deterministic(self):
        self.assertEqual(run()['missions'], run()['missions'])


if __name__ == '__main__': unittest.main()
