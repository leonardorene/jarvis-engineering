from datetime import datetime, timezone
import json
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import proactive as p
from intel import adapters, contracts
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
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false',
                           *args], capture_output=True, text=True, check=True).stdout.strip()


class GitRepoCase(unittest.TestCase):
    """A real local repo: base -> feat merged (--no-ff) -> target; `outside` is a side commit not in target."""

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


class ReleaseRevisionBindingTests(GitRepoCase):
    """Increment B: completion/merge provenance, canonical gates and required CI checks all bound to one immutable revision."""

    def setUp(self):
        self.snap = snapshot(); self.patch_a = None
        self.i = 'SNL-12'; self.T = self.target
        self.pr = next(x for x in self.snap['pull_requests'] if x['number'] == 12); self.pr['merge_commit'] = self.merge
        self.snap['repositories'] = {'o/r': {'available': True, 'path': str(self.repo)}}
        self.ci = [{'name': 'unit', 'status': 'pass', 'at': '2026-11-30T12:00:00Z', 'sha': self.T}]
        self.ev = {'gates': {'unit': {'status': 'pass', 'revision': self.T}}}
        self.pr_no = 12

    def links(self): return [{'issue': self.i, 'repo': 'o/r', 'number': self.pr_no}]

    def analysis(self):
        """Analysis of the CURRENT snapshot (so it carries its digest), with optional analysis-side patches."""
        a = pipeline.analyze(self.snap, context(), registry())
        if self.patch_a: self.patch_a(a)
        return a

    def issue(self, iid): return next(x for x in self.snap['issues'] if x['id'] == iid)

    def run_(self, ev=None, ci=None, revision=None, required=None, checks=('unit',), snap=0, a=None):
        return p.release_readiness(self.analysis() if a is None else a, [self.i] if required is None else required, self.ci if ci is None else ci,
                                   {self.i: self.ev if ev is None else ev}, self.T if revision is None else revision,
                                   self.snap if snap == 0 else snap, list(checks) if checks is not None else None, self.links())

    def test_verified_evidence_is_ready(self):
        self.assertEqual(self.run_(), {'ready': True, 'revision': self.T, 'reasons': []})
        self.assertTrue(self.run_(revision=self.merge, ev={'gates': {'unit': {'status': 'pass', 'revision': self.merge}}},
                                  ci=[{'name': 'unit', 'status': 'pass', 'at': 1, 'sha': self.merge}])['ready'])  # merge == target

    def test_missing_or_mutable_target_revision(self):
        r = p.release_readiness(self.analysis(), [self.i], self.ci, {self.i: self.ev}, None, self.snap, ['unit'])
        self.assertFalse(r['ready']); self.assertIn('target revision not declared', r['reasons'])
        for rev in ('main', 'v1.0', self.T[:12], self.T.upper(), self.T + 'a', ''):
            r = self.run_(revision=rev); self.assertFalse(r['ready'], rev)
            self.assertIn('target revision is not an immutable full commit SHA', r['reasons'])

    def test_caller_booleans_are_not_evidence(self):
        r = self.run_(snap=None, ev={**self.ev, 'completed': True, 'merged': True, 'revision': self.T})
        self.assertFalse(r['ready']); self.assertIn('no snapshot: completion and merge not verifiable', r['reasons'])

    def test_snapshot_bound_by_digest(self):
        a = self.analysis(); self.assertTrue(a['snapshot_digest'].startswith('sha256:'))
        roundtrip = json.loads(json.dumps(self.snap, indent=3))  # formatting/key order do not matter
        self.assertTrue(self.run_(a=a, snap=roundtrip)['ready'])
        # a different snapshot with the same (absent) acquired_at is rejected, even if it would itself pass
        other = json.loads(json.dumps(self.snap)); other['issues'][0]['title'] += ' (edited)'
        self.assertEqual(self.snap['acquired_at'], other['acquired_at'])
        r = self.run_(a=a, snap=other); self.assertFalse(r['ready'])
        self.assertIn('snapshot digest differs from the one the analysis consumed', r['reasons'])
        stamped = json.loads(json.dumps(self.snap)); stamped['acquired_at'] = '2026-11-30T00:00:00Z'
        self.assertIn('snapshot digest differs from the one the analysis consumed', self.run_(a=a, snap=stamped)['reasons'])
        legacy = dict(a); del legacy['snapshot_digest']
        self.assertIn('analysis carries no snapshot digest (re-run analyze)', self.run_(a=legacy)['reasons'])
        self.assertNotEqual(contracts.snapshot_digest(self.snap), contracts.snapshot_digest(other))

    def test_completion_from_snapshot(self):
        self.issue(self.i)['state_type'] = 'canceled'
        self.assertIn(f'{self.i}: issue canceled, not completed', self.run_()['reasons'])
        self.issue(self.i)['state_type'] = None
        r = self.run_(); self.assertFalse(r['ready'])  # v0.5 no longer reports it closed
        self.snap['issues'] = [x for x in self.snap['issues'] if x['id'] != self.i]
        self.assertIn(f'{self.i}: unknown issue', self.run_()['reasons'])

    def test_merge_provenance(self):
        ref = f'{self.i}: PR o/r#12'
        self.pr['state'] = 'open'; self.assertIn(f"{self.i}: mapped PR o/r#12 is 'open', not merged", self.run_()['reasons']); self.pr['state'] = 'merged'
        self.pr['merge_commit'] = None; self.assertIn(f'{ref}: merge commit not in snapshot as a full SHA', self.run_()['reasons'])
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

    def test_canonical_gates_include_spec_profiles_and_mission(self):
        self.i = 'SNL-1'  # spec requires e2e on top of the service_logic profile
        self.snap['pull_requests'].append({**self.pr, 'number': 99, 'issue_refs': ['SNL-1']}); self.pr_no = 99
        unit = {'status': 'pass', 'revision': self.T}
        self.assertEqual(self.run_(ev={'gates': {'unit': unit}})['reasons'], ['SNL-1: gate e2e not passed'])
        self.assertTrue(self.run_(ev={'gates': {'unit': unit, 'e2e': unit}})['ready'])
        r = self.run_(ev={'profile': 'high_risk', 'gates': {'unit': unit, 'e2e': unit}})
        self.assertEqual(r['reasons'], ['SNL-1: gate independent_review not passed', 'SNL-1: gate integration not passed'])
        self.assertIn("SNL-1: declared quality profile 'nope' unknown", self.run_(ev={'profile': 'nope', 'gates': {'unit': unit, 'e2e': unit}})['reasons'])
        both = {'gates': {'unit': unit, 'e2e': unit}}
        cases = [({'gates': ['contract']}, 'SNL-1: gate contract not passed'),
                 ({'spec_required_gates': ['core_e2e']}, 'SNL-1: gate core_e2e not passed'),
                 ({'profiles': ['integration']}, 'SNL-1: gate integration not passed'),
                 ({'profiles': ['made_up']}, "SNL-1: canonical quality profile 'made_up' unknown")]
        for qg, reason in cases:
            self.patch_a = lambda a, qg=qg: a['missions'].__setitem__('SNL-1', {'mission': {'quality_gates': qg}})
            self.assertIn(reason, self.run_(ev=both)['reasons'], qg)
        self.patch_a = lambda a: a['assessments']['SNL-1']['risk'].__setitem__('profiles', ['user_journey'])
        self.assertEqual(self.run_(ev=both)['reasons'], ['SNL-1: analysis assessment differs from snapshot', 'SNL-1: gate integration not passed'])
        self.patch_a = lambda a: a['assessments'].pop('SNL-1')
        self.assertIn('SNL-1: no v0.5 assessment, canonical gates unknown', self.run_(ev=both)['reasons'])

    def test_gates_bound_to_revision(self):
        other = 'b' * 40
        self.assertEqual(self.run_(ev={'gates': {'unit': {'status': 'pass', 'revision': other}}})['reasons'], [f'{self.i}: gate unit passed on another revision'])
        self.assertEqual(self.run_(ev={'gates': {'unit': 'pass'}})['reasons'], [f'{self.i}: gate unit not bound to a revision'])
        self.assertIn(f'{self.i}: gate unit not passed', self.run_(ev={'gates': {'unit': {'status': 'fail', 'revision': self.T}}})['reasons'])
        self.assertIn(f'{self.i}: gate unit not passed', self.run_(ev={'gates': ['unit']})['reasons'])

    def test_required_checks_inventory(self):
        r = self.run_(checks=None); self.assertFalse(r['ready']); self.assertIn('required CI checks not declared (explicit inventory needed)', r['reasons'])
        self.assertIn('required CI checks not declared (explicit inventory needed)', self.run_(checks=())['reasons'])
        self.assertEqual(self.run_(checks=('unit', 'lint'))['reasons'], ['ci lint: no run on target revision'])  # one green check is not enough
        other = 'b' * 40
        self.assertEqual(self.run_(ci=[{'name': 'unit', 'status': 'pass', 'at': 1, 'sha': other}])['reasons'], ['ci unit: no run on target revision'])
        self.assertEqual(self.run_(ci=[{'name': 'unit', 'status': 'pass', 'at': 1}])['reasons'], ['ci unit: no run on target revision'])
        r = self.run_(ci=[{'name': 'unit', 'status': 'fail', 'at': 1, 'sha': self.T}, {'name': 'unit', 'status': 'pass', 'at': 2, 'sha': other}])
        self.assertEqual(r['reasons'], ['ci unit: fail'])
        self.assertTrue(self.run_(ci=[{'name': 'unit', 'status': 'fail', 'at': 1, 'sha': self.T}, {'name': 'unit', 'status': 'pass', 'at': 3, 'sha': self.T}])['ready'])
        self.assertEqual(self.run_(ci=self.ci + [{'name': 'docs', 'status': 'fail', 'at': '2026-11-30T13:00:00Z', 'sha': self.T}])['reasons'], ['ci docs (not required): fail'])
        self.assertTrue(self.run_(ci=self.ci + [{'name': 'docs', 'status': 'fail', 'at': 3, 'sha': other}])['ready'])

    def test_ci_timestamps_are_utc_chronological(self):
        T = self.T
        # 10:00-03:00 is 13:00Z: later than 12:30Z although it sorts first lexicographically
        ci = [{'name': 'unit', 'status': 'fail', 'at': '2026-11-30T12:30:00Z', 'sha': T}, {'name': 'unit', 'status': 'pass', 'at': '2026-11-30T10:00:00-03:00', 'sha': T}]
        self.assertTrue(self.run_(ci=ci)['ready'])
        ci = [{'name': 'unit', 'status': 'pass', 'at': '2026-11-30T12:30:00Z', 'sha': T}, {'name': 'unit', 'status': 'fail', 'at': '2026-11-30T10:00:00-03:00', 'sha': T}]
        self.assertEqual(self.run_(ci=ci)['reasons'], ['ci unit: fail'])
        self.assertEqual(p.regressions(ci), [{'name': 'unit', 'kind': 'regression'}])
        # epoch numbers and aware strings order consistently on one UTC axis
        ci = [{'name': 'unit', 'status': 'fail', 'at': datetime(2026, 11, 30, 12, tzinfo=timezone.utc).timestamp(), 'sha': T},
              {'name': 'unit', 'status': 'pass', 'at': '2026-11-30T12:00:01+00:00', 'sha': T}]
        self.assertTrue(self.run_(ci=ci)['ready'])
        for at in ('2026-11-30T12:00:00', 'yesterday', '2026-13-01T00:00:00Z', '', True, None, float('nan'), float('inf'), [1]):
            r = self.run_(ci=self.ci + [{'name': 'unit', 'status': 'pass', 'at': at, 'sha': T}])
            self.assertFalse(r['ready'], at); self.assertIn('ci entry 1: timestamp invalid or without UTC offset', r['reasons'])
        same = [{'name': 'unit', 'status': 'pass', 'at': '2026-11-30T12:00:00Z', 'sha': T}, {'name': 'unit', 'status': 'fail', 'at': '2026-11-30T09:00:00-03:00', 'sha': T}]
        self.assertIn('ci unit: conflicting runs at the same time on target revision', self.run_(ci=same)['reasons'])

    def test_malformed_inputs_fail_closed_without_crash(self):
        bad_ci = [{'name': 'unit', 'status': 'pass', 'sha': self.T}, 'x', {'name': 'unit', 'status': 'pass', 'at': True}]
        self.assertEqual(p.regressions(bad_ci), [])
        r = self.run_(ci=bad_ci + self.ci); self.assertFalse(r['ready'])
        self.assertEqual([x for x in r['reasons'] if x.startswith('ci entry')],
                         ['ci entry 0: timestamp invalid or without UTC offset', 'ci entry 1: malformed (needs name, status, at)', 'ci entry 2: timestamp invalid or without UTC offset'])
        self.assertIn('ci: history is not a list', self.run_(ci={'unit': 'pass'})['reasons'])
        a = self.analysis()
        self.assertIn('evidence malformed', p.release_readiness(a, [self.i], self.ci, ['x'], self.T, self.snap, ['unit'])['reasons'])
        self.assertIn('required issues malformed', p.release_readiness(a, 'SNL-12', self.ci, None, self.T, self.snap, ['unit'])['reasons'])
        self.assertIn('analysis malformed', p.release_readiness([], [self.i], self.ci, None, self.T, self.snap, ['unit'])['reasons'])
        self.assertFalse(p.health_report(a, bad_ci)['release']['ready'])
        self.assertIn('snapshot digest differs from the one the analysis consumed', self.run_(a=a, snap={'issues': float('nan')})['reasons'])

    def test_health_report(self):
        r = p.health_report(self.analysis(), self.ci, [self.i], {self.i: self.ev}, self.T, self.snap, ['unit'], self.links())
        self.assertIn('release link map not provided (explicit issue -> repo/PR map required)',
                      p.health_report(self.analysis(), self.ci, [self.i], {self.i: self.ev}, self.T, self.snap, ['unit'])['release']['reasons'])
        self.assertTrue(r['release']['ready']); self.assertEqual(r['release']['revision'], self.T)


class MergeCommitAcquisitionTests(GitRepoCase):
    """The real path: gh export (`mergeCommit.oid`) -> snapshot (--repositories) -> analyze -> proactive CLI."""

    def test_adapter_requests_and_normalizes_merge_commit(self):
        self.assertIn('mergeCommit', adapters.PR_FIELDS.split(','))
        seen = {}
        def runner(cmd, **kw):
            seen['cmd'] = cmd
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([{'number': 1, 'state': 'MERGED', 'title': 'SNL-12', 'mergeCommit': {'oid': self.merge.upper()}}]), stderr='')
        pr, = adapters.fetch_prs('o/r', runner=runner)
        self.assertIn('mergeCommit', seen['cmd'][seen['cmd'].index('--json') + 1]); self.assertEqual(pr['merge_commit'], self.merge)
        self.assertIsNone(contracts.normalize_pr({'number': 2, 'state': 'OPEN', 'mergeCommit': None}, 'o/r')['merge_commit'])
        self.assertIsNone(contracts.normalize_pr({'number': 3, 'state': 'MERGED', 'mergeCommit': 'abc'}, 'o/r')['merge_commit'])

    def test_end_to_end_from_export(self):
        root = Path(p.__file__).resolve().parent; fx = root / 'intel' / 'fixtures'
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            prs = json.loads((fx / 'prs.json').read_text())
            for x in prs:
                if x['number'] == 12: x['mergeCommit'] = {'oid': self.merge}
            (d / 'prs.json').write_text(json.dumps(prs))
            (d / 'repos.json').write_text(json.dumps({'o/r': {'available': True, 'path': str(self.repo)}}))
            (d / 'ci.json').write_text(json.dumps([{'name': 'unit', 'status': 'pass', 'at': '2026-11-30T12:00:00Z', 'sha': self.target}]))
            (d / 'ev.json').write_text(json.dumps({'SNL-12': {'gates': {'unit': {'status': 'pass', 'revision': self.target}}}}))
            (d / 'links.json').write_text(json.dumps([{'issue': 'SNL-12', 'repo': 'o/r', 'number': 12}]))
            run = lambda *c: subprocess.run([sys.executable, *map(str, c)], capture_output=True, text=True)
            snap = run(root / 'jarvis_intel.py', 'snapshot', '--linear', fx / 'backlog.json', '--prs', f'o/r={d / "prs.json"}',
                       '--executions', fx / 'executions.json', '--repositories', d / 'repos.json')
            self.assertEqual(snap.returncode, 0, snap.stderr); (d / 'snap.json').write_text(snap.stdout)
            ana = run(root / 'jarvis_intel.py', 'analyze', d / 'snap.json', '--context', fx / 'context.json')
            self.assertEqual(ana.returncode, 0, ana.stderr); (d / 'a.json').write_text(ana.stdout)
            base = [root / 'proactive.py', d / 'a.json', '--snapshot', d / 'snap.json', '--ci', d / 'ci.json', '--evidence', d / 'ev.json',
                    '--release-required', 'SNL-12', '--required-check', 'unit', '--links', d / 'links.json']
            rel = lambda *extra: (lambda r: (r.returncode, json.loads(r.stdout)['release']))(run(*base, *extra))
            self.assertEqual(rel('--revision', self.target), (0, {'ready': True, 'revision': self.target, 'reasons': []}))
            self.assertFalse(rel('--revision', self.outside)[1]['ready'])  # merge not contained
            # a snapshot edited after analysis is rejected
            s = json.loads(snap.stdout); s['issues'][0]['title'] = 'x'; (d / 'snap2.json').write_text(json.dumps(s))
            code, r = rel('--revision', self.target, '--snapshot', d / 'snap2.json')
            self.assertIn('snapshot digest differs from the one the analysis consumed', r['reasons'])
            # without mergeCommit in the export the release stays closed
            for x in prs: x.pop('mergeCommit', None)
            (d / 'prs.json').write_text(json.dumps(prs))
            snap3 = run(root / 'jarvis_intel.py', 'snapshot', '--linear', fx / 'backlog.json', '--prs', f'o/r={d / "prs.json"}',
                        '--executions', fx / 'executions.json', '--repositories', d / 'repos.json').stdout
            (d / 'snap3.json').write_text(snap3)
            (d / 'a3.json').write_text(run(root / 'jarvis_intel.py', 'analyze', d / 'snap3.json', '--context', fx / 'context.json').stdout)
            r = run(root / 'proactive.py', d / 'a3.json', *base[2:], '--snapshot', d / 'snap3.json', '--revision', self.target)
            r = json.loads(r.stdout)['release']
            self.assertFalse(r['ready']); self.assertIn('SNL-12: PR o/r#12: merge commit not in snapshot as a full SHA', r['reasons'])

    def test_cli_unreadable_inputs(self):
        root = Path(p.__file__).resolve().parent
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / 'broken').write_text('{not json'); (d / 'list').write_text('[]')
            run = lambda *c: subprocess.run([sys.executable, str(root / 'proactive.py'), *map(str, c)], capture_output=True, text=True)
            r = run(d / 'broken', '--revision', self.target); self.assertEqual(r.returncode, 1); self.assertFalse(json.loads(r.stdout)['release']['ready'])
            r = run(d / 'list', '--revision', self.target); self.assertEqual(r.returncode, 1)
            self.assertTrue(json.loads(r.stdout)['release']['reasons'][-1].startswith('analysis malformed'))
            (d / 'a.json').write_text(json.dumps(pipeline.analyze(snapshot(), context(), registry())))
            r = run(d / 'a.json', '--ci', d / 'broken', '--revision', self.target, '--required-check', 'unit')
            self.assertEqual(r.returncode, 0); rel = json.loads(r.stdout)['release']
            self.assertFalse(rel['ready']); self.assertIn('ci unreadable: JSONDecodeError', rel['reasons'])

if __name__ == '__main__': unittest.main()
