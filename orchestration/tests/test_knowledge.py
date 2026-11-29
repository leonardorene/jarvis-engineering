import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import knowledge as k

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)


def rec(i, kind='fact', text='x', **kw):
    base = {'id': i, 'kind': kind, 'text': text, 'status': 'active', 'created_at': '2026-11-01T00:00:00Z'}
    if kind in ('fact', 'decision'): base['evidence_ref'] = 'ev'
    base.update(kw); return base


class KnowledgeTests(unittest.TestCase):
    def test_kind_rules(self):
        self.assertEqual(k.record_errors(rec('f1')), [])
        self.assertTrue(k.record_errors({**rec('f1'), 'evidence_ref': None}))
        self.assertTrue(k.record_errors(rec('d1', 'decision', approved_by='op', based_on=['nope']), known_ids={'f1'}))
        self.assertTrue(k.record_errors(rec('d1', 'decision', based_on=['f1']), known_ids={'f1'}))
        self.assertEqual(k.record_errors(rec('d1', 'decision', approved_by='op', based_on=['f1']), known_ids={'f1'}), [])
        self.assertTrue(k.record_errors(rec('h1', 'hypothesis', approved_by='op')))

    def test_append_rejects_duplicate_id_and_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 's.jsonl'; k.append(p, rec('f1'))
            with self.assertRaises(ValueError): k.append(p, rec('f1'))
            with self.assertRaises(ValueError): k.append(p, rec('d1', 'decision', approved_by='op', based_on=['ghost']))
            self.assertEqual(len(k.load(p)), 1)

    def test_retrieve_is_mission_oriented_and_skips_inactive(self):
        rs = [rec('a', text='quota reserve policy for codex'), rec('b', text='unrelated gardening'),
              rec('c', text='codex quota reserve', status='obsolete'), rec('d', 'decision', text='codex quota reserve policy', approved_by='o', based_on=['a'])]
        out = k.retrieve(rs, 'codex quota reserve')
        self.assertEqual([o['id'] for o in out], ['d', 'a']); self.assertEqual(k.retrieve(rs, 'zzz'), [])

    def test_duplicates_contradictions_obsolete(self):
        rs = [rec('a', text='codex quota resets after five hours'), rec('b', text='codex quota resets after five hours'),
              rec('c', text='other', subject='s', value=1), rec('d', text='other2', subject='s', value=2),
              rec('e', text='old', superseded_by='a'), rec('f', text='stale', created_at='2026-01-01T00:00:00Z')]
        self.assertEqual(k.find_duplicates(rs), [('a', 'b')])
        self.assertEqual(k.find_contradictions(rs), [{'subject': 's', 'ids': ['c', 'd']}])
        ob = {o['id']: o['why'] for o in k.find_obsolete(rs, NOW)}
        naive = k.find_obsolete([rec('n', created_at='2026-01-01T00:00:00')], NOW); self.assertEqual(len(naive), 1)
        self.assertTrue(k.record_errors(rec('x', created_at='yesterday')))
        self.assertIn('superseded', ob['e']); self.assertIn('90 days', ob['f']); self.assertNotIn('a', ob)

    def test_patterns_strategies_efficacy(self):
        ev = [{'kind': 'failure', 'signature': 'lock-timeout', 'task_id': 't1', 'strategy': 's1'},
              {'kind': 'failure', 'signature': 'lock-timeout', 'task_id': 't2'},
              {'kind': 'failure', 'signature': 'once', 'task_id': 't3'}, {'kind': 'success', 'strategy': 's1', 'task_id': 't4'}]
        pats = k.failure_patterns(ev); self.assertEqual([p['signature'] for p in pats], ['lock-timeout'])
        self.assertEqual(k.successful_strategies(ev), [{'strategy': 's1', 'success': 1, 'failure': 1}])
        eff = k.model_efficacy([{'model': 'm', 'outcome': 'accepted', 'rework_cycles': 1}, {'model': 'm', 'outcome': 'rejected', 'rework_cycles': None},
                                {'model': 'n', 'outcome': 'in_progress', 'rework_cycles': 0}])
        self.assertEqual(eff['m']['acceptance_rate'], 0.5); self.assertIsNone(eff['n']['acceptance_rate'])

    def test_recommendations_never_auto_apply(self):
        recs = k.recommendations(k.failure_patterns([{'kind': 'failure', 'signature': 's', 'task_id': 'a'}, {'kind': 'failure', 'signature': 's', 'task_id': 'b'}]), {'s': 'skill'})
        self.assertEqual(recs[0]['target'], 'skill'); self.assertFalse(recs[0]['auto_apply']); self.assertTrue(recs[0]['requires_review'])

    def test_feedback_and_trace(self):
        ok = k.feedback_record({'status': 'passed', 'summary': 's', 'evidence_ref': 'e'}, 'f1', '2026-11-29T00:00:00Z')
        bad = k.feedback_record({'status': 'failed', 'summary': 's'}, 'h1', '2026-11-29T00:00:00Z')
        self.assertEqual((ok['kind'], bad['kind']), ('fact', 'hypothesis')); self.assertEqual(k.record_errors(ok), []); self.assertEqual(k.record_errors(bad), [])
        rs = [ok, rec('d1', 'decision', approved_by='op', based_on=['f1'])]
        self.assertEqual([t['id'] for t in k.trace(rs, 'd1')], ['d1', 'f1'])


if __name__ == '__main__': unittest.main()
