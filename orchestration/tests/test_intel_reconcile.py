import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intel_helpers import *
from intel import reconcile as _reconcile
import functools

ALL = {'github': True, 'executions': True}
reconcile = functools.partial(_reconcile.reconcile, collected=ALL)


def kinds(res, **where):
    return sorted((f['kind'], f['issue'], f['pr']) for f in res['findings'] if all(f[k] == v for k, v in where.items()))


def mk(i, state, **kw):
    base = {'id': i, 'title': i, 'state': state, 'state_type': {'Done': 'completed', 'In Progress': 'started', 'Todo': 'unstarted'}[state]}
    return dict(base, **kw)


def pr(n, state='merged', ci='success', refs=(), draft=False):
    return {'repo': 'o/r', 'number': n, 'state': state, 'ci': ci, 'issue_refs': list(refs), 'draft': draft}


def ex(tid, complete=True, unmet=()):
    return {'task_id': tid, 'state': 'complete' if complete else 'implementing', 'complete': complete, 'tests_required_unmet': list(unmet)}


class ReconcileTests(unittest.TestCase):
    def test_fixture_divergences(self):
        s = snapshot(); r = reconcile(s['issues'], s['pull_requests'], s['executions'])
        self.assertEqual(r['external_changes'], 'none'); self.assertEqual(r['mode'], 'read-only')
        self.assertEqual(kinds(r, kind='done_without_evidence'), [('done_without_evidence', i, None) for i in ('SNL-1', 'SNL-11', 'SNL-13')])
        self.assertEqual(kinds(r, kind='pr_without_issue'), [('pr_without_issue', None, 'o/r#14')])
        self.assertEqual({f['pr'] for f in r['findings'] if f['kind'] == 'pending_tests'}, {'o/r#10', 'o/r#13', 'o/r#14'})
        self.assertEqual(r['findings'][0]['severity'], 'high')
        self.assertNotIn('Reopen', ' '.join(f['recommendation'] for f in r['findings']))

    def test_done_with_merged_green_pr_or_complete_execution_is_clean(self):
        self.assertEqual(reconcile([mk('A-1', 'Done')], [pr(1, refs=['A-1'])], [])['findings'], [])
        self.assertEqual(reconcile([mk('A-1', 'Done')], [], [ex('A-1')])['findings'], [])

    def test_done_with_failed_ci_or_incomplete_execution_lacks_evidence(self):
        r = reconcile([mk('A-1', 'Done')], [pr(1, ci='failure', refs=['A-1'])], [ex('A-1', complete=False)])
        self.assertIn('done_without_evidence', {f['kind'] for f in r['findings']}); self.assertIn('pending_tests', {f['kind'] for f in r['findings']})
        r = reconcile([mk('A-1', 'Done')], [], [ex('A-1', unmet=['unit'])])
        self.assertEqual([f['kind'] for f in r['findings']], ['done_without_evidence'])

    def test_unknown_ci_is_not_treated_as_success(self):
        r = reconcile([mk('A-1', 'Done')], [pr(1, ci='unknown', refs=['A-1'])], [])
        self.assertEqual({f['kind'] for f in r['findings']}, {'evidence_not_collected', 'pending_tests'})

    def test_open_pr_without_issue_only_when_open(self):
        self.assertEqual(kinds(reconcile([], [pr(1, 'open', 'success')], [])), [('pr_without_issue', None, 'o/r#1')])
        self.assertEqual(reconcile([], [pr(2, 'merged')], [])['findings'], []); self.assertEqual(reconcile([], [pr(3, 'closed', 'none')], [])['findings'], [])

    def test_pr_referencing_unknown_issue_is_low_severity_info(self):
        f = reconcile([], [pr(1, 'open', refs=['ZZ-9'])], [])['findings']
        self.assertEqual([(x['kind'], x['severity']) for x in f], [('pr_unknown_issue', 'low')])

    def test_pending_tests_on_open_pr(self):
        for ci, sev, draft in (('pending', 'medium', False), ('pending', 'low', True), ('failure', 'high', True), ('none', 'medium', False)):
            f = reconcile([mk('A-1', 'In Progress')], [pr(1, 'open', ci, ['A-1'], draft)], [])['findings']
            self.assertEqual([(x['kind'], x['severity']) for x in f], [('pending_tests', sev)], (ci, draft))

    def test_merged_pr_but_issue_not_done(self):
        f = reconcile([mk('A-1', 'In Progress')], [pr(1, refs=['A-1'])], [])['findings']
        self.assertEqual([x['kind'] for x in f], ['merged_pr_issue_open'])

    def test_done_issue_with_open_pr(self):
        f = reconcile([mk('A-1', 'Done')], [pr(1, 'open', refs=['A-1'])], [ex('A-1')])['findings']
        self.assertIn('done_with_open_pr', {x['kind'] for x in f})

    def test_started_without_any_trace(self):
        self.assertEqual([f['kind'] for f in reconcile([mk('A-1', 'In Progress')], [], [])['findings']], ['started_without_trace'])

    def test_consistent_state_has_no_findings_and_inputs_not_mutated(self):
        issues, prs = [mk('A-1', 'In Progress')], [pr(1, 'open', 'success', ['A-1'])]
        before = copy.deepcopy((issues, prs))
        self.assertEqual(reconcile(issues, prs, [])['findings'], []); self.assertEqual((issues, prs), before)

    def test_no_external_state_mutation_api_exists(self):
        import intel.reconcile as m
        src = Path(m.__file__).read_text()
        for banned in ('subprocess', 'save_issue', 'gh ', 'requests', 'urllib'): self.assertNotIn(banned, src)


if __name__ == '__main__': unittest.main()
