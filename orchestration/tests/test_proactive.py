import json
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import proactive as p
from intel_helpers import context, pipeline, registry, snapshot


def analysis(): return pipeline.analyze(snapshot(), context(), registry())


class ProactiveTests(unittest.TestCase):
    def test_report_reuses_v05_and_is_read_only(self):
        a = analysis(); before = json.dumps(a, sort_keys=True)
        r = p.health_report(a, release_required=['SNL-1'])
        self.assertEqual(json.dumps(a, sort_keys=True), before); self.assertTrue(r['read_only'])
        self.assertEqual(r['counts'], a['counts'])
        self.assertEqual([m['id'] for m in r['next_missions']], [x['id'] for x in a['prioritization']['ranking'][:3]])
        self.assertEqual({b['id'] for b in p.blocked(a)}, {x['id'] for x in a['readiness'] if x['status'] == 'blocked'})

    def test_regressions(self):
        ci = [{'name': 'unit', 'status': 'pass', 'at': 1}, {'name': 'unit', 'status': 'fail', 'at': 2},
              {'name': 'lint', 'status': 'fail', 'at': 1}, {'name': 'lint', 'status': 'fail', 'at': 2}, {'name': 'ok', 'status': 'pass', 'at': 1}]
        self.assertEqual({x['name']: x['kind'] for x in p.regressions(ci)}, {'unit': 'regression', 'lint': 'recurring_failure'})

    def test_parallel_serializes_scope_conflicts(self):
        a = {'readiness': [{'id': 'A', 'status': 'ready', 'reasons': []}, {'id': 'B', 'status': 'ready', 'reasons': []}, {'id': 'C', 'status': 'blocked', 'reasons': []}],
             'graph': {'explicit': [], 'scope_conflicts': [{'issues': ['A', 'B']}]}}
        self.assertEqual(p.parallel_opportunities(a)['batches'], [['A'], ['B']])
        a['graph']['scope_conflicts'] = []
        self.assertEqual(p.parallel_opportunities(a)['batches'], [['A', 'B']])

    def test_dedup_and_reappearance(self):
        rep = p.health_report(analysis())
        with tempfile.TemporaryDirectory() as d:
            seen = Path(d) / 'seen'
            self.assertEqual(len(p.new_alerts(rep['alerts'] + rep['alerts'][:1], seen)), len(rep['alerts']))
            self.assertEqual(p.new_alerts(rep['alerts'], seen), [])
            self.assertEqual(p.new_alerts([], seen), [])
            self.assertEqual(len(p.new_alerts(rep['alerts'], seen)), len(rep['alerts']))

    def test_recommendations_are_proposals(self):
        self.assertTrue(all(r['auto_apply'] is False for r in p.recommend(analysis())))


def git(repo, *args):
    import subprocess
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false',
                           *args], capture_output=True, text=True, check=True).stdout.strip()


class ReleaseRevisionBindingTests(unittest.TestCase):
    """Increment B: completion/merge provenance, canonical gates and required CI checks all bound to one immutable revision."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); repo = Path(cls.tmp.name) / 'r'; repo.mkdir(); cls.repo = repo
        git(repo, 'init', '-q', '-b', 'main'); git(repo, 'commit', '-q', '--allow-empty', '-m', 'base')
        git(repo, 'checkout', '-q', '-b', 'feat'); git(repo, 'commit', '-q', '--allow-empty', '-m', 'feat')
        git(repo, 'checkout', '-q', 'main'); git(repo, 'merge', '-q', '--no-ff', 'feat', '-m', 'merge feat')
        cls.merge = git(repo, 'rev-parse', 'HEAD')
        git(repo, 'commit', '-q', '--allow-empty', '-m', 'after'); cls.target = git(repo, 'rev-parse', 'HEAD')
        git(repo, 'checkout', '-q', '-b', 'side', cls.merge + '~1'); git(repo, 'commit', '-q', '--allow-empty', '-m', 'side')
        cls.outside = git(repo, 'rev-parse', 'HEAD')

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def setUp(self):
        self.snap = snapshot(); self.a = pipeline.analyze(self.snap, context(), registry())
        self.i = 'SNL-12'; self.T = self.target
        self.pr = next(x for x in self.snap['pull_requests'] if x['number'] == 12); self.pr['merge_commit'] = self.merge
        self.snap['repositories'] = {'o/r': {'available': True, 'path': str(self.repo)}}
        self.ci = [{'name': 'unit', 'status': 'pass', 'at': 2, 'sha': self.T}]
        self.ev = {'gates': {'unit': {'status': 'pass', 'revision': self.T}}}

    def issue(self, iid): return next(x for x in self.snap['issues'] if x['id'] == iid)

    def run_(self, ev=None, ci=None, revision=None, required=None, checks=('unit',), snap=0):
        return p.release_readiness(self.a, [self.i] if required is None else required, self.ci if ci is None else ci,
                                   {self.i: self.ev if ev is None else ev}, self.T if revision is None else revision,
                                   self.snap if snap == 0 else snap, list(checks) if checks is not None else None)

    def test_verified_evidence_is_ready(self):
        self.assertEqual(self.run_(), {'ready': True, 'revision': self.T, 'reasons': []})
        self.assertTrue(self.run_(revision=self.merge, ev={'gates': {'unit': {'status': 'pass', 'revision': self.merge}}},
                                  ci=[{'name': 'unit', 'status': 'pass', 'at': 1, 'sha': self.merge}])['ready'])  # merge == target

    def test_missing_or_mutable_target_revision(self):
        r = p.release_readiness(self.a, [self.i], self.ci, {self.i: self.ev}, None, self.snap, ['unit'])
        self.assertFalse(r['ready']); self.assertIn('target revision not declared', r['reasons'])
        for rev in ('main', 'v1.0', self.T[:12], self.T.upper(), self.T + 'a', ''):
            r = self.run_(revision=rev); self.assertFalse(r['ready'], rev)
            self.assertIn('target revision is not an immutable full commit SHA', r['reasons'])

    def test_caller_booleans_are_not_evidence(self):
        r = self.run_(snap=None, ev={**self.ev, 'completed': True, 'merged': True, 'revision': self.T})
        self.assertFalse(r['ready']); self.assertIn('no snapshot: completion and merge not verifiable', r['reasons'])

    def test_completion_from_snapshot(self):
        self.issue(self.i)['state_type'] = 'canceled'
        self.assertIn(f'{self.i}: issue canceled, not completed', self.run_()['reasons'])
        self.issue(self.i)['state_type'] = None
        self.assertIn(f"{self.i}: snapshot state None is not completed", self.run_()['reasons'])
        self.snap['issues'] = [x for x in self.snap['issues'] if x['id'] != self.i]
        self.assertIn(f'{self.i}: not in snapshot, completion not verifiable', self.run_()['reasons'])

    def test_merge_provenance(self):
        ref = f'{self.i}: PR o/r#12'
        self.pr['state'] = 'open'; self.assertIn(f'{self.i}: no merged pull request linked in snapshot', self.run_()['reasons']); self.pr['state'] = 'merged'
        del self.pr['merge_commit']; self.assertIn(f'{ref}: merge commit not in snapshot as a full SHA', self.run_()['reasons'])
        self.pr['merge_commit'] = 'feat'; self.assertIn(f'{ref}: merge commit not in snapshot as a full SHA', self.run_()['reasons'])
        self.pr['merge_commit'] = self.outside
        self.assertIn(f'{ref}: merge commit {self.outside} not contained in target revision', self.run_()['reasons'])
        self.pr['merge_commit'] = 'f' * 40; self.assertIn(f'{ref}: merge ancestry check failed', self.run_()['reasons'])
        self.pr['merge_commit'] = self.merge; self.snap['repositories'] = {}
        self.assertIn(f'{ref}: repository path not in snapshot, merge ancestry not verifiable', self.run_()['reasons'])
        self.snap['repositories'] = {'o/r': {'path': str(self.repo)}}
        r = self.run_(revision='e' * 40, ev={'gates': {'unit': {'status': 'pass', 'revision': 'e' * 40}}},
                      ci=[{'name': 'unit', 'status': 'pass', 'at': 1, 'sha': 'e' * 40}])
        self.assertEqual(r['reasons'], [f'{ref}: target revision not found in o/r'])
        self.snap['acquired_at'] = '2026-01-01T00:00:00Z'
        self.assertIn('snapshot does not match the analysis (acquired_at differs)', self.run_()['reasons'])

    def test_canonical_gates_include_spec_and_profile(self):
        self.i = 'SNL-1'  # spec requires e2e on top of the service_logic profile
        self.snap['pull_requests'].append({**self.pr, 'number': 99, 'issue_refs': ['SNL-1']})
        unit = {'status': 'pass', 'revision': self.T}
        self.assertEqual(self.run_(ev={'gates': {'unit': unit}})['reasons'], ['SNL-1: gate e2e not passed'])
        self.assertTrue(self.run_(ev={'gates': {'unit': unit, 'e2e': unit}})['ready'])
        r = self.run_(ev={'profile': 'high_risk', 'gates': {'unit': unit, 'e2e': unit}})
        self.assertEqual(r['reasons'], ['SNL-1: gate independent_review not passed', 'SNL-1: gate integration not passed'])
        self.assertIn("SNL-1: declared quality profile 'nope' unknown", self.run_(ev={'profile': 'nope', 'gates': {'unit': unit, 'e2e': unit}})['reasons'])
        self.a['missions']['SNL-1'] = {'mission': {'quality_gates': {'gates': ['contract']}}}
        self.assertIn('SNL-1: gate contract not passed', self.run_(ev={'gates': {'unit': unit, 'e2e': unit}})['reasons'])
        del self.a['assessments']['SNL-1']
        self.assertIn('SNL-1: no v0.5 assessment, canonical gates unknown', self.run_(ev={'gates': {'unit': unit, 'e2e': unit}})['reasons'])

    def test_gates_bound_to_revision(self):
        other = 'b' * 40
        self.assertEqual(self.run_(ev={'gates': {'unit': {'status': 'pass', 'revision': other}}})['reasons'], [f'{self.i}: gate unit passed on another revision'])
        self.assertEqual(self.run_(ev={'gates': {'unit': 'pass'}})['reasons'], [f'{self.i}: gate unit not bound to a revision'])
        self.assertIn(f'{self.i}: gate unit not passed', self.run_(ev={'gates': {'unit': {'status': 'fail', 'revision': self.T}}})['reasons'])
        self.assertIn(f'{self.i}: gate unit not passed', self.run_(ev={'gates': ['unit']})['reasons'])

    def test_required_checks_inventory(self):
        r = self.run_(checks=None); self.assertFalse(r['ready']); self.assertIn('required CI checks not declared (explicit inventory needed)', r['reasons'])
        self.assertIn('required CI checks not declared (explicit inventory needed)', self.run_(checks=())['reasons'])
        r = self.run_(checks=('unit', 'lint')); self.assertEqual(r['reasons'], ['ci lint: no run on target revision'])  # one green check is not enough
        other = 'b' * 40
        self.assertEqual(self.run_(ci=[{'name': 'unit', 'status': 'pass', 'at': 1, 'sha': other}])['reasons'], ['ci unit: no run on target revision'])
        self.assertEqual(self.run_(ci=[{'name': 'unit', 'status': 'pass', 'at': 1}])['reasons'], ['ci unit: no run on target revision'])
        r = self.run_(ci=[{'name': 'unit', 'status': 'fail', 'at': 1, 'sha': self.T}, {'name': 'unit', 'status': 'pass', 'at': 2, 'sha': other}])
        self.assertEqual(r['reasons'], ['ci unit: fail'])
        self.assertTrue(self.run_(ci=[{'name': 'unit', 'status': 'fail', 'at': 1, 'sha': self.T}, {'name': 'unit', 'status': 'pass', 'at': 3, 'sha': self.T}])['ready'])
        r = self.run_(ci=self.ci + [{'name': 'docs', 'status': 'fail', 'at': 3, 'sha': self.T}])
        self.assertEqual(r['reasons'], ['ci docs (not required): fail'])
        self.assertTrue(self.run_(ci=self.ci + [{'name': 'docs', 'status': 'fail', 'at': 3, 'sha': other}])['ready'])

    def test_malformed_inputs_fail_closed_without_crash(self):
        bad_ci = [{'name': 'unit', 'status': 'pass', 'sha': self.T}, 'x', {'name': 'unit', 'status': 'pass', 'at': True}]
        self.assertEqual(p.regressions(bad_ci), [])
        r = self.run_(ci=bad_ci + self.ci); self.assertFalse(r['ready'])
        self.assertEqual([x for x in r['reasons'] if 'malformed' in x], ['ci entry 0: malformed (needs name, status, at)', 'ci entry 1: malformed (needs name, status, at)', 'ci entry 2: malformed (needs name, status, at)'])
        mixed = self.ci + [{'name': 'unit', 'status': 'pass', 'at': '2026-01-01', 'sha': self.T}]
        self.assertEqual(p.regressions(mixed), []); self.assertIn('ci: mixed timestamp types, order undefined', self.run_(ci=mixed)['reasons'])
        self.assertIn('ci: history is not a list', self.run_(ci={'unit': 'pass'})['reasons'])
        self.assertIn('evidence malformed', p.release_readiness(self.a, [self.i], self.ci, ['x'], self.T, self.snap, ['unit'])['reasons'])
        self.assertIn('required issues malformed', p.release_readiness(self.a, 'SNL-12', self.ci, None, self.T, self.snap, ['unit'])['reasons'])
        self.assertIn('analysis malformed', p.release_readiness([], [self.i], self.ci, None, self.T, self.snap, ['unit'])['reasons'])
        self.assertFalse(p.health_report(self.a, bad_ci)['release']['ready'])

    def test_health_report_and_cli(self):
        import subprocess
        r = p.health_report(self.a, self.ci, [self.i], {self.i: self.ev}, self.T, self.snap, ['unit'])
        self.assertTrue(r['release']['ready']); self.assertEqual(r['release']['revision'], self.T)
        with tempfile.TemporaryDirectory() as d:
            files = {'a': self.a, 'ci': self.ci, 'ev': {self.i: self.ev}, 's': self.snap}
            for k, v in files.items(): (Path(d) / k).write_text(json.dumps(v))
            (Path(d) / 'broken').write_text('{not json')
            base = [sys.executable, str(Path(p.__file__)), str(Path(d) / 'a'), '--ci', str(Path(d) / 'ci'), '--evidence', str(Path(d) / 'ev'),
                    '--snapshot', str(Path(d) / 's'), '--release-required', self.i]
            def out(*extra, analysis_path=None):
                cmd = list(base) if analysis_path is None else [base[0], base[1], analysis_path] + base[3:]
                res = subprocess.run(cmd + list(extra), capture_output=True, text=True)
                return res.returncode, json.loads(res.stdout)['release']
            self.assertTrue(out('--revision', self.T, '--required-check', 'unit')[1]['ready'])
            self.assertIn('required CI checks not declared (explicit inventory needed)', out('--revision', self.T)[1]['reasons'])
            self.assertFalse(out('--revision', 'b' * 40, '--required-check', 'unit')[1]['ready'])
            code, rel = out('--revision', self.T, '--required-check', 'unit', '--ci', str(Path(d) / 'broken'))
            self.assertEqual(code, 0); self.assertFalse(rel['ready']); self.assertIn('ci unreadable: JSONDecodeError', rel['reasons'])
            code, rel = out('--revision', self.T, analysis_path=str(Path(d) / 'broken'))
            self.assertEqual(code, 1); self.assertFalse(rel['ready'])
            (Path(d) / 'list').write_text('[]')
            code, rel = out('--revision', self.T, analysis_path=str(Path(d) / 'list'))
            self.assertEqual(code, 1); self.assertFalse(rel['ready']); self.assertTrue(rel['reasons'][-1].startswith('analysis malformed'))

if __name__ == '__main__': unittest.main()
