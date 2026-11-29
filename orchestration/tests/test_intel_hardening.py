"""Negative scenarios: unknown is never treated as confirmed-clear, and heuristics never lower a requirement."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intel_helpers import *
from intel import contracts, graph, pipeline, readiness, reconcile as rec, risk
from test_intel_readiness import classify, codes
from test_intel_reconcile import ex, mk, pr

ALL = {'github': True, 'executions': True}


def issue(i, state='Todo', scope=('x/y',), blocked_by=(), desc=None, labels=(), blocks=()):
    d = desc if desc is not None else '## Acceptance\n1. Given a, when b, then c.\n\n## Scope\n' + ''.join(f'- `{s}`\n' for s in scope) + '\n## Repos\n- core\n'
    return contracts.normalize_issue({'id': i, 'title': i, 'status': state, 'statusType': {'Done': 'completed', 'In Progress': 'started', 'Todo': 'unstarted', 'Canceled': 'canceled'}[state],
                                      'description': d, 'labels': list(labels),
                                      'relations': {'blockedBy': [{'id': b} for b in blocked_by], 'blocks': [{'id': b} for b in blocks], 'relatedTo': []}})


def run(issues, ctx, prs=()):
    ib = {i['id']: i for i in issues}; rep = graph.analyze(issues)
    return {i['id']: readiness.classify(i, ib, rep, ctx, [], prs) for i in issues}, rep


CTX = {'authorizations': {'A': True, 'B': True, 'C': True}, 'workspaces': {'core': {'available': True}}, 'claims': [], 'available_gates': []}


class OwnershipTests(unittest.TestCase):
    def test_missing_claim_registry_blocks_but_empty_registry_confirms_none(self):
        i = [issue('A')]
        got, _ = run(i, {k: v for k, v in CTX.items() if k != 'claims'})
        self.assertEqual(got['A']['status'], 'blocked'); self.assertIn('ownership_unknown', codes(got['A']))
        self.assertEqual(run(i, CTX)[0]['A']['status'], 'ready')

    def test_explicit_dependency_does_not_hide_scope_conflict_with_active_agent(self):
        a, b = issue('A', 'Todo', ('x/y',), blocked_by=['B']), issue('B', 'In Progress', ('x/y/z',))
        got, rep = run([a, b], CTX)
        self.assertEqual(got['A']['status'], 'blocked')
        self.assertIn('ownership_conflict', codes(got['A']))
        self.assertEqual([c['ordered_by_dependency'] for c in rep['scope_conflicts']], [True])

    def test_open_pr_or_claim_makes_other_issue_active_for_conflicts(self):
        a, b = issue('A', 'Todo', ('x/y',)), issue('B', 'Todo', ('x/y',))
        got, _ = run([a, b], CTX, [pr(1, 'open', 'pending', ['B'])])
        self.assertIn('ownership_conflict', codes(got['A']))

    def test_completed_ordering_dependency_is_not_a_conflict(self):
        got, _ = run([issue('A', 'Todo', ('x/y',), blocked_by=['B']), issue('B', 'Done', ('x/y',))], CTX)
        self.assertEqual(got['A']['status'], 'ready')


class TransitiveTests(unittest.TestCase):
    def test_blocked_by_cycle_through_a_chain(self):
        got, _ = run([issue('A', blocked_by=['B']), issue('B', blocked_by=['C']), issue('C', blocked_by=['D']), issue('D', blocked_by=['C'])], CTX)
        self.assertIn('blocked_by_cycle', codes(got['A'])); self.assertIn('blocked_by_cycle', codes(got['B']))
        self.assertIn('dependency_cycle', codes(got['C'])); self.assertNotIn('blocked_by_cycle', codes(got['C']))

    def test_blocked_by_unresolved_and_canceled_beyond_direct_dependency(self):
        got, _ = run([issue('A', blocked_by=['B']), issue('B', blocked_by=['GHOST-1']), issue('C', blocked_by=['D']), issue('D', 'Canceled')], CTX)
        self.assertIn('blocked_by_unresolved_dependency', codes(got['A'])); self.assertIn('dependency_unresolved', codes(got['B']))
        self.assertNotIn('blocked_by_unresolved_dependency', codes(got['B']))
        self.assertIn('dependency_canceled', codes(got['C']))

    def test_completed_dependency_stops_the_walk(self):
        got, _ = run([issue('A', blocked_by=['B']), issue('B', 'Done', blocked_by=['GHOST-1'])], CTX)
        self.assertEqual(got['A']['status'], 'ready')


class ReconcileEvidenceTests(unittest.TestCase):
    def kinds(self, issues, prs, execs, collected):
        return [f['kind'] for f in rec.reconcile(issues, prs, execs, collected)['findings']]

    def test_nothing_collected_is_not_missing_evidence(self):
        r = rec.reconcile([mk('A-1', 'Done'), mk('A-2', 'In Progress')], [], [])
        self.assertEqual({f['kind'] for f in r['findings']}, {'evidence_not_collected'})
        self.assertNotIn('reopen', ' '.join(f['recommendation'] for f in r['findings']).lower())

    def test_one_source_collected_is_still_not_conclusive(self):
        self.assertEqual(self.kinds([mk('A-1', 'Done')], [], [], {'github': True}), ['evidence_not_collected'])

    def test_absent_after_full_query_is_reported_for_human_review_not_reopen(self):
        r = rec.reconcile([mk('A-1', 'Done')], [], [], ALL)
        self.assertEqual([f['kind'] for f in r['findings']], ['done_without_evidence'])
        self.assertNotIn('reopen', r['findings'][0]['recommendation'].lower().replace('not a reason to reopen', ''))

    def test_contradictory_evidence(self):
        for prs, execs in (([pr(1, refs=['A-1'])], [ex('A-1', unmet=['unit'])]), ([pr(1, ci='failure', refs=['A-1'])], [ex('A-1')])):
            self.assertEqual(self.kinds([mk('A-1', 'Done')], prs, execs, ALL)[0], 'evidence_contradictory')

    def test_merged_pr_with_unobserved_ci_is_not_collected(self):
        self.assertIn('evidence_not_collected', self.kinds([mk('A-1', 'Done')], [pr(1, ci='unknown', refs=['A-1'])], [], ALL))

    def test_started_without_trace_requires_both_sources(self):
        self.assertEqual(self.kinds([mk('A-1', 'In Progress')], [], [], {}), ['evidence_not_collected'])
        self.assertEqual(self.kinds([mk('A-1', 'In Progress')], [], [], ALL), ['started_without_trace'])

    def test_pipeline_derives_collection_from_snapshot_provenance(self):
        s = snapshot()
        self.assertEqual(pipeline.collected_sources(s), {'github': bool(s['sources'].get('github', {}).get('repos')), 'executions': 'executions' in s['sources']})
        self.assertEqual(pipeline.collected_sources({'sources': {'linear': {}}}), {'github': False, 'executions': False})
        self.assertFalse(pipeline.collected_sources({'sources': {'github': {'repos': ['o/r'], 'truncated': ['o/r']}, 'executions': {}}})['github'])


class RiskHeuristicTests(unittest.TestCase):
    def test_keyword_risk_is_labelled_heuristic_and_low_asks_for_review(self):
        r = risk.classify_risk(issue('A', desc='## Acceptance\n1. Given x, when y, then z.\n## Scope\n- `docs/x`\n'))
        self.assertEqual((r['level'], r['basis'], r['review']), ('low', 'heuristic', 'recommended'))

    def test_explicit_label_can_raise_risk_and_gate(self):
        a = risk.assess(issue('A', desc='## Acceptance\n1. Given x, when y, then z.\n## Scope\n- `docs/x`\n', labels=['risk:high', 'gate:independent_review']))
        self.assertEqual((a['risk']['level'], a['risk']['basis']), ('high', 'explicit'))
        self.assertIn('independent_review', a['gates']); self.assertIn('independent_review', a['spec_required_gates'])

    def test_explicit_low_never_lowers_keyword_high_and_requires_review(self):
        r = risk.classify_risk(issue('A', desc='## Acceptance\n1. Given a payment, when refunded, then credits return.\n## Scope\n- `core/pay`\n', labels=['risk:low']))
        self.assertEqual((r['level'], r['review']), ('high', 'required')); self.assertIn('high_risk', r['profiles'])

    def test_unknown_labels_are_ignored_and_reported(self):
        r = risk.classify_risk(issue('A', labels=['risk:extreme', 'gate:nonsense']))
        self.assertEqual(r['explicit']['ignored'], ['gate:nonsense', 'risk:extreme'])
        self.assertNotEqual(r['level'], 'extreme')

    def test_underspecified_issue_stays_unknown_and_needs_human_review(self):
        r = risk.classify_risk(issue('A', desc=''))
        self.assertEqual((r['level'], r['review']), ('unknown', 'required'))

    def test_explicit_label_on_underspecified_issue_does_not_make_it_plannable_by_itself(self):
        a = risk.assess(issue('A', desc='', labels=['risk:low']))
        self.assertEqual(a['complexity']['level'], 'unknown')


if __name__ == '__main__':
    unittest.main()
