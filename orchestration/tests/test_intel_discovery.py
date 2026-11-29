import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from intel import adapters, contracts, graph

FIX = Path(__file__).resolve().parents[1] / 'intel' / 'fixtures'


def issues():
    return [contracts.normalize_issue(r) for r in adapters.load_linear_export(FIX / 'backlog.json')]


def by_id():
    return {i['id']: i for i in issues()}


class DiscoveryTests(unittest.TestCase):
    def test_issue_normalization_extracts_contract_fields(self):
        i = by_id()['SNL-3']
        self.assertEqual(i['state_type'], 'unstarted'); self.assertEqual(i['priority'], 2)
        self.assertEqual(i['blocked_by'], ['SNL-1']); self.assertEqual(i['blocks'], ['SNL-4'])
        self.assertEqual(i['acceptance_criteria'], ['Reschedule API returns 409 for stale slots', 'Contract documented'])
        self.assertEqual(i['scope'], ['backend/core/booking']); self.assertEqual(i['repos'], ['core'])
        self.assertEqual(i['specs'][0]['title'], 'Specification')

    def test_given_when_then_in_portuguese_is_one_criterion(self):
        ac = by_id()['SNL-4']['acceptance_criteria']
        self.assertEqual(len(ac), 1); self.assertTrue(ac[0].startswith('Dado') and 'Então' in ac[0])

    def test_missing_relations_are_not_empty_relations(self):
        self.assertFalse(by_id()['SNL-9']['relations_known']); self.assertTrue(by_id()['SNL-3']['relations_known'])

    def test_unknown_priority_and_state_stay_unknown(self):
        i = contracts.normalize_issue({'id': 'X-1', 'title': 't', 'priority': None, 'statusType': 'weird'})
        self.assertIsNone(i['priority']); self.assertIsNone(i['state_type']); self.assertFalse(i['description_present'])

    def test_issue_mention_tags_become_labels(self):
        i = contracts.normalize_issue({'id': 'XY-1', 'description': 'See <issue id="u" label="XY-2" href="h" /> now'})
        self.assertEqual(i['mentions'], ['XY-2'])

    def test_ci_states(self):
        c = contracts.ci_state
        self.assertEqual(c(None), 'unknown'); self.assertEqual(c([]), 'none')
        self.assertEqual(c([{'conclusion': 'SUCCESS'}, {'conclusion': 'SKIPPED'}]), 'success')
        self.assertEqual(c([{'conclusion': 'SUCCESS'}, {'status': 'IN_PROGRESS', 'conclusion': ''}]), 'pending')
        self.assertEqual(c([{'conclusion': 'FAILURE'}, {'status': 'IN_PROGRESS', 'conclusion': ''}]), 'failure')
        self.assertEqual(c([{'state': 'SUCCESS'}]), 'success')

    def test_pr_normalization_links_issues(self):
        raw = json.loads((FIX / 'prs.json').read_text())
        prs = {p['number']: contracts.normalize_pr(p, 'org/repo') for p in raw}
        self.assertEqual(prs[10]['issue_refs'], ['SNL-2']); self.assertTrue(prs[10]['draft']); self.assertEqual(prs[10]['ci'], 'pending')
        self.assertEqual(prs[14]['issue_refs'], []); self.assertEqual(prs[14]['ci'], 'unknown')
        self.assertEqual(prs[12]['state'], 'merged')

    def test_github_adapter_is_read_only(self):
        calls = []
        def runner(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout='[]', stderr='')
        self.assertEqual(adapters.fetch_prs('o/r', runner=runner), [])
        self.assertEqual(calls[0][:3], ['gh', 'pr', 'list'])
        for bad in (['pr', 'merge', '1'], ['pr', 'close', '1'], ['issue', 'edit', '1'], ['api', '-X', 'POST', 'x'], ['repo', 'delete', 'o/r']):
            with self.assertRaises(adapters.ReadOnlyViolation): adapters.run_gh(bad, runner)
        self.assertEqual(len(calls), 1)

    def test_github_failure_is_reported_not_hidden(self):
        runner = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout='', stderr='auth required')
        with self.assertRaises(RuntimeError): adapters.fetch_prs('o/r', runner=runner)

    def test_snapshot_is_deterministic(self):
        raw = adapters.load_linear_export(FIX / 'backlog.json')
        a = contracts.build_snapshot(raw); b = contracts.build_snapshot(list(reversed(raw)))
        self.assertEqual(a, b)


class GraphTests(unittest.TestCase):
    def setUp(self): self.g = graph.analyze(issues())

    def test_explicit_edges_come_from_relations_both_directions(self):
        pairs = {(e['from'], e['depends_on']) for e in self.g['explicit']}
        self.assertIn(('SNL-3', 'SNL-1'), pairs); self.assertIn(('SNL-4', 'SNL-3'), pairs)
        self.assertTrue(all(e['kind'] == 'explicit' for e in self.g['explicit']))

    def test_inverse_blocks_alone_creates_the_edge(self):
        a = contracts.normalize_issue({'id': 'A-1', 'relations': {'blocks': [{'id': 'A-2'}]}})
        b = contracts.normalize_issue({'id': 'A-2', 'relations': {}})
        self.assertEqual(graph.explicit_edges([a, b])['A-2'], {'A-1'})

    def test_cycle_detected_and_excluded_from_order(self):
        self.assertEqual(self.g['cycles'], [['SNL-6', 'SNL-7']])
        self.assertTrue({'SNL-6', 'SNL-7'}.isdisjoint(self.g['order'])); self.assertEqual(self.g['excluded_from_order'], ['SNL-6', 'SNL-7'])

    def test_topological_order_puts_dependencies_first(self):
        o = self.g['order']
        self.assertLess(o.index('SNL-1'), o.index('SNL-3')); self.assertLess(o.index('SNL-3'), o.index('SNL-4'))

    def test_self_loop_is_a_cycle(self):
        self.assertEqual(graph.find_cycles({'A': {'A'}}), [['A']])
        self.assertEqual(graph.topological_order({'A': {'A'}, 'B': set()}), (['B'], ['A']))

    def test_mention_without_relation_is_only_a_hypothesis(self):
        h = [x for x in self.g['hypotheses'] if x['from'] == 'SNL-10']
        self.assertEqual([(x['depends_on'], x['kind']) for x in h], [('SNL-3', 'hypothesis')])
        self.assertNotIn(('SNL-10', 'SNL-3'), {(e['from'], e['depends_on']) for e in self.g['explicit']})
        self.assertEqual(self.g['deps']['SNL-10'], [])

    def test_related_link_is_not_a_hypothesis(self):
        a = contracts.normalize_issue({'id': 'A-1', 'description': 'see A-2', 'relations': {'relatedTo': [{'id': 'A-2'}]}})
        b = contracts.normalize_issue({'id': 'A-2', 'relations': {}})
        self.assertEqual(graph.analyze([a, b])['hypotheses'], [])

    def test_conflicting_scope_between_unordered_open_issues(self):
        c = self.g['scope_conflicts']
        self.assertEqual([x['issues'] for x in c], [['SNL-3', 'SNL-8']])
        self.assertIn('backend/core/booking/reschedule', c[0]['shared_scope'])

    def test_scope_conflict_is_kept_but_marked_when_ordered_by_dependency(self):
        a = contracts.normalize_issue({'id': 'A-1', 'statusType': 'unstarted', 'description': '## Scope\n- `x/y`', 'relations': {}})
        b = contracts.normalize_issue({'id': 'A-2', 'statusType': 'unstarted', 'description': '## Scope\n- `x/y/z`', 'relations': {'blockedBy': [{'id': 'A-1'}]}})
        c = graph.analyze([a, b])['scope_conflicts']
        self.assertEqual([(x['issues'], x['ordered_by_dependency']) for x in c], [(['A-1', 'A-2'], True)])

    def test_unrelated_prefix_names_do_not_overlap(self):
        self.assertFalse(graph._overlap('backend/core', 'backend/core2'))

    def test_unresolved_reference_is_reported(self):
        a = contracts.normalize_issue({'id': 'A-1', 'relations': {'blockedBy': [{'id': 'GONE-9'}]}})
        self.assertEqual(graph.analyze([a])['unresolved_refs'], [('A-1', 'GONE-9')])


if __name__ == '__main__': unittest.main()
