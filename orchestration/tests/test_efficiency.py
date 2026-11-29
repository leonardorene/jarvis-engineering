import copy
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import efficiency as e


def row(**kw):
    base = {'task_id': 't1', 'agent_id': 'a1', 'provider': 'copilot', 'model': 'm1', 'reasoning': 'low', 'tokens_input': 100,
            'tokens_output': 50, 'context_tokens': 1000, 'elapsed_seconds': 10, 'outcome': 'accepted', 'rework_cycles': 0,
            'human_interventions': 0, 'origin': 'observed'}
    base.update(kw); return base


class EfficiencyTests(unittest.TestCase):
    def test_registry_valid_and_unknown_not_guessed(self):
        self.assertEqual(e.registry_errors(), [])
        bad = copy.deepcopy(e.REGISTRY); bad['models'][0]['facts']['price'] = {'value': 1, 'origin': 'unknown'}
        self.assertTrue(e.registry_errors(bad))
        noev = copy.deepcopy(e.REGISTRY); del noev['models'][1]['facts']['code_edit']['evidence_ref']
        self.assertTrue(any('evidence_ref' in x for x in e.registry_errors(noev)))

    def test_sufficient_models_filters_tier_and_needs(self):
        self.assertEqual([m['model'] for m in e.sufficient_models('medium', ['code_edit'])], ['claude-sonnet-5.5'])
        self.assertEqual(e.sufficient_models('high'), [])
        self.assertEqual(e.sufficient_models('low', ['price']), [])

    def test_ledger_validation_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'l.jsonl'
            e.ledger_append(p, row()); e.ledger_append(p, row(tokens_input=None, tokens_output=None, task_id='t2'))
            self.assertEqual(len(e.ledger_load(p)), 2)
            with self.assertRaises(ValueError): e.ledger_append(p, row(tokens_input=-1))
            with self.assertRaises(ValueError): e.ledger_append(p, row(outcome='done'))
            incomplete = row(); del incomplete['model']
            with self.assertRaises(ValueError): e.ledger_append(p, incomplete)
            self.assertEqual(len(e.ledger_load(p)), 2)
        self.assertEqual(e.ledger_load('/nonexistent/ledger'), [])

    def test_aggregate_unmeasured_stays_none(self):
        rows = [row(), row(task_id='t2', tokens_input=None, tokens_output=None)]
        a = e.aggregate(rows, 'task_id')
        self.assertEqual(a['t1']['tokens_per_accepted_measured'], 150)
        self.assertIsNone(a['t2']['tokens_per_accepted_measured']); self.assertIsNone(a['t2']['tokens_input'])
        self.assertEqual(e.aggregate(rows, 'model')['m1']['measured_accepted'], 1)

    def test_compare_needs_samples_and_two_models(self):
        rows = [row(model='a', tokens_input=100) for _ in range(3)] + [row(model='b', tokens_input=300) for _ in range(3)]
        c = e.compare_models(rows); self.assertEqual(c['most_efficient_measured'], 'a')
        self.assertIsNone(e.compare_models(rows[:3] + rows[3:4])['most_efficient_measured'])

    def test_flags(self):
        rows = [row(context_tokens=500000), row(task_id='t2', rework_cycles=3, human_interventions=2)]
        kinds = {(f['task_id'], f['kind']) for f in e.flag_issues(rows)}
        self.assertEqual(kinds, {('t1', 'context_excess'), ('t2', 'rework'), ('t2', 'human_interventions')})
        self.assertEqual(e.flag_issues([row()]), [])

    def test_budget_respects_reserve_and_unknown(self):
        self.assertFalse(e.plan_budget('low', None)['admit'])
        self.assertFalse(e.plan_budget('low', 19)['admit']); self.assertTrue(e.plan_budget('low', 20)['admit'])
        self.assertFalse(e.plan_budget('low', 5)['admit'])
        r = e.plan_budget('medium', 50); self.assertTrue(r['admit']); self.assertEqual(r['spendable_percent'], 30)

    def test_projection(self):
        self.assertFalse(e.project_quota([(0, 10), (100, 20)])['projected'])
        p = e.project_quota([(0, 10), (3600, 20), (7200, 30)])
        self.assertEqual(p['burn_percent_per_hour'], 10); self.assertEqual(p['seconds_to_reserve'], 3600 * 5)
        self.assertIsNone(e.project_quota([(0, 30), (1, 30), (2, 30)])['seconds_to_reserve'])

    def test_reuse_advice(self):
        t = {'workspace': '/w'}
        agents = [{'id': 'b', 'provider': 'p', 'workspace': '/w', 'context_tokens': 9, 'state': 'idle'},
                  {'id': 'a', 'provider': 'p', 'workspace': '/w', 'context_tokens': 5, 'state': 'running'},
                  {'id': 'c', 'provider': 'p', 'workspace': '/x', 'context_tokens': 1, 'state': 'idle'}]
        self.assertEqual(e.reuse_advice(agents, t)['agent_id'], 'b')
        agents[0]['context_tokens'] = 10 ** 9
        self.assertEqual(e.reuse_advice(agents, t)['action'], 'create')

    def test_parallelism(self):
        tasks = [{'id': 'a', 'depends_on': [], 'files': ['x']}, {'id': 'b', 'depends_on': [], 'files': ['y']},
                 {'id': 'c', 'depends_on': [], 'files': ['x']}, {'id': 'd', 'depends_on': ['a', 'b'], 'files': []}]
        r = e.parallelism_advice(tasks)
        self.assertEqual(r['batches'], [['a', 'b'], ['c', 'd']])
        cyc = e.parallelism_advice([{'id': 'a', 'depends_on': ['b'], 'files': []}, {'id': 'b', 'depends_on': ['a'], 'files': []}])
        self.assertEqual(cyc['blocked'], ['a', 'b'])


if __name__ == '__main__': unittest.main()
