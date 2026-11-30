"""Release provenance as ONE end-to-end contract: raw tracker/PR export -> snapshot -> analysis/mission -> release readiness.

Every test is one row of PROVENANCE-MATRIX.md (the test name starts with the invariant id). Each row builds the full chain the
way `jarvis_intel.py snapshot` / `analyze` do (normalize_pr + build_snapshot, JSON round-trips), against a real temporary git
repository, then mutates exactly one stage and expects `ready: false` with the named reason. The positive row proves the
unmutated chain is ready, so every negative is caused by its mutation alone.
"""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import proactive as p
from intel import adapters, contracts, pipeline

FX = ROOT / 'intel' / 'fixtures'
ISSUE = 'SNL-12'  # completed in the fixture backlog, linked to merged PR #12, canonical gates ['unit']


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false',
                           *args], capture_output=True, text=True, check=True).stdout.strip()


class Chain:
    """Raw inputs for the whole chain; `run()` builds snapshot and analysis from them and evaluates readiness."""

    def __init__(self, repo, merge, target):
        self.backlog = adapters.load_linear_export(FX / 'backlog.json')
        self.prs = json.loads((FX / 'prs.json').read_text())
        for x in self.prs:
            if x['number'] == 12: x['mergeCommit'] = {'oid': merge}
        self.repositories = {'o/r': {'available': True, 'path': str(repo)}}
        self.revision = target
        self.ci = [{'name': 'unit', 'status': 'pass', 'at': '2026-11-30T12:00:00Z', 'sha': target},
                   {'name': 'lint', 'status': 'pass', 'at': '2026-11-30T12:01:00+00:00', 'sha': target}]
        self.required_checks = ['unit', 'lint']
        self.evidence = {ISSUE: {'gates': {'unit': {'status': 'pass', 'revision': target}}}}
        self.required = [ISSUE]
        self.after_snapshot = None   # mutate the snapshot AFTER analysis (tampering / substitution)
        self.after_analysis = None   # mutate the analysis after it was produced

    def raw_pr(self, number): return next(x for x in self.prs if x['number'] == number)
    def raw_issue(self, iid): return next(x for x in self.backlog if x['id'] == iid)

    def build(self):
        prs = [contracts.normalize_pr(x, 'o/r') for x in self.prs]
        snap = json.loads(json.dumps(contracts.build_snapshot(copy.deepcopy(self.backlog), prs, adapters.load_json(FX / 'executions.json'),
                                                              copy.deepcopy(self.repositories)), sort_keys=True))
        analysis = json.loads(json.dumps(pipeline.analyze(snap, adapters.load_json(FX / 'context.json')), sort_keys=True))
        presented = copy.deepcopy(snap)
        if self.after_snapshot: presented = self.after_snapshot(presented) or presented
        if self.after_analysis: analysis = self.after_analysis(analysis) or analysis
        return presented, analysis

    def run(self):
        snap, analysis = self.build()
        return p.release_readiness(analysis, self.required, self.ci, self.evidence, self.revision, snap, self.required_checks)


class ProvenanceMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); repo = Path(cls.tmp.name) / 'r'; repo.mkdir(); cls.repo = repo
        git(repo, 'init', '-q', '-b', 'main'); git(repo, 'commit', '-q', '--allow-empty', '-m', 'base')
        git(repo, 'checkout', '-q', '-b', 'feat'); git(repo, 'commit', '-q', '--allow-empty', '-m', 'SNL-12')
        git(repo, 'checkout', '-q', 'main'); git(repo, 'merge', '-q', '--no-ff', 'feat', '-m', 'Merge PR 12')
        cls.merge = git(repo, 'rev-parse', 'HEAD')
        git(repo, 'commit', '-q', '--allow-empty', '-m', 'after'); cls.target = git(repo, 'rev-parse', 'HEAD')
        git(repo, 'checkout', '-q', '-b', 'side', cls.merge + '~1'); git(repo, 'commit', '-q', '--allow-empty', '-m', 'unmerged')
        cls.outside = git(repo, 'rev-parse', 'HEAD')

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def setUp(self): self.c = Chain(self.repo, self.merge, self.target)

    def blocked(self, *reasons):
        r = self.c.run()
        self.assertFalse(r['ready'], r)
        for x in reasons: self.assertIn(x, r['reasons'])
        return r

    def rebind(self, sha):
        """Move every revision-bound input (gates, CI) to `sha`, so only the merge/revision relation is under test."""
        self.c.revision = sha
        self.c.evidence = {ISSUE: {'gates': {'unit': {'status': 'pass', 'revision': sha}}}}
        for x in self.c.ci: x['sha'] = sha

    # ---- baseline -------------------------------------------------------------------------------------------------------
    def test_OK1_unmutated_chain_is_ready(self):
        self.assertEqual(self.c.run(), {'ready': True, 'revision': self.target, 'reasons': []})

    def test_OK2_cli_chain_matches_in_process(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); run = lambda *a: subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True)
            for name, data in (('prs', self.c.prs), ('repos', self.c.repositories), ('ci', self.c.ci), ('ev', self.c.evidence)):
                (d / f'{name}.json').write_text(json.dumps(data))
            s = run(ROOT / 'jarvis_intel.py', 'snapshot', '--linear', FX / 'backlog.json', '--prs', f'o/r={d / "prs.json"}',
                    '--executions', FX / 'executions.json', '--repositories', d / 'repos.json')
            (d / 'snap.json').write_text(s.stdout)
            a = run(ROOT / 'jarvis_intel.py', 'analyze', d / 'snap.json', '--context', FX / 'context.json'); (d / 'a.json').write_text(a.stdout)
            r = run(ROOT / 'proactive.py', d / 'a.json', '--snapshot', d / 'snap.json', '--ci', d / 'ci.json', '--evidence', d / 'ev.json',
                    '--release-required', ISSUE, '--required-check', 'unit', '--required-check', 'lint', '--revision', self.target)
            self.assertEqual(json.loads(r.stdout)['release'], {'ready': True, 'revision': self.target, 'reasons': []})
            self.assertEqual(json.loads(a.stdout)['snapshot_digest'], contracts.snapshot_digest(json.loads(s.stdout)))

    # ---- S: snapshot <-> analysis binding --------------------------------------------------------------------------------
    def test_S1_snapshot_mutated_after_analysis(self):
        def edit(s): next(x for x in s['issues'] if x['id'] == 'SNL-1')['title'] = 'edited'
        self.c.after_snapshot = edit; self.blocked('snapshot digest differs from the one the analysis consumed')

    def test_S2_snapshot_swapped_same_acquired_at(self):
        def swap(s): next(x for x in s['pull_requests'] if x['number'] == 12)['merge_commit'] = self.outside
        self.c.after_snapshot = swap; self.blocked('snapshot digest differs from the one the analysis consumed')

    def test_S3_snapshot_restamped(self):
        self.c.after_snapshot = lambda s: {**s, 'acquired_at': '2026-11-30T00:00:00Z'}
        self.blocked('snapshot digest differs from the one the analysis consumed')

    def test_S4_snapshot_reformatted_is_same_content(self):
        self.c.after_snapshot = lambda s: json.loads(json.dumps(s, indent=4, sort_keys=False))
        self.assertTrue(self.c.run()['ready'])

    def test_S5_analysis_without_digest(self):
        self.c.after_analysis = lambda a: {k: v for k, v in a.items() if k != 'snapshot_digest'}
        self.blocked('analysis carries no snapshot digest (re-run analyze)')

    def test_S6_snapshot_missing(self):
        self.c.after_snapshot = lambda s: 'absent'
        self.blocked('no snapshot: completion and merge not verifiable')

    def test_S7_snapshot_unserializable(self):
        self.c.after_snapshot = lambda s: {**s, 'issues': float('nan')}
        self.blocked('snapshot digest differs from the one the analysis consumed')

    # ---- A: analysis integrity ---------------------------------------------------------------------------------------------
    def test_A1_analysis_drops_a_gate(self):
        self.c.raw_issue(ISSUE)['labels'] = sorted((self.c.raw_issue(ISSUE).get('labels') or []) + ['gate:integration'])
        def drop(a):
            for k in ('gates', 'spec_required_gates'): a['assessments'][ISSUE][k] = [g for g in a['assessments'][ISSUE][k] if g != 'integration']
        self.c.after_analysis = drop
        self.blocked(f'{ISSUE}: analysis assessment differs from snapshot', f'{ISSUE}: gate integration not passed')

    def test_A2_analysis_claims_closed_for_open_issue(self):
        self.c.raw_issue(ISSUE)['statusType'] = 'started'
        def close(a):
            next(r for r in a['readiness'] if r['id'] == ISSUE).update(status='closed', reasons=[])
        self.c.after_analysis = close
        self.blocked(f"{ISSUE}: snapshot state 'started' is not completed")

    def test_A3_analysis_without_assessment(self):
        self.c.after_analysis = lambda a: a['assessments'].pop(ISSUE) and None
        self.blocked(f'{ISSUE}: no v0.5 assessment, canonical gates unknown')

    def test_A4_analysis_profile_divergent(self):
        self.c.after_analysis = lambda a: a['assessments'][ISSUE]['risk'].__setitem__('profiles', ['contract_only'])
        self.blocked(f'{ISSUE}: analysis assessment differs from snapshot')

    # ---- M: mission ----------------------------------------------------------------------------------------------------------
    def test_M1_spec_gate_only_in_mission(self):
        self.c.after_analysis = lambda a: a['missions'].__setitem__(ISSUE, {'mission': {'quality_gates': {
            'profiles': ['service_logic'], 'gates': ['unit'], 'spec_required_gates': ['e2e']}}})
        self.blocked(f'{ISSUE}: gate e2e not passed', f'{ISSUE}: mission quality gates differ from snapshot assessment')

    def test_M2_mission_unknown_profile(self):
        self.c.after_analysis = lambda a: a['missions'].__setitem__(ISSUE, {'mission': {'quality_gates': {'profiles': ['made_up'], 'gates': ['unit']}}})
        self.blocked(f"{ISSUE}: canonical quality profile 'made_up' unknown")

    def test_M3_spec_required_gate_from_tracker(self):
        self.c.required = ['SNL-1']  # its spec requires e2e; give it a merged PR so only gates are under test
        self.c.prs.append({**self.c.raw_pr(12), 'number': 99, 'title': 'SNL-1 fix', 'body': 'Resolves SNL-1', 'mergeCommit': {'oid': self.merge}})
        self.c.evidence = {'SNL-1': {'gates': {'unit': {'status': 'pass', 'revision': self.target}}}}
        self.blocked('SNL-1: gate e2e not passed')
        self.c.evidence['SNL-1']['gates']['e2e'] = {'status': 'pass', 'revision': self.target}
        self.assertTrue(self.c.run()['ready'])

    # ---- I: issue --------------------------------------------------------------------------------------------------------------
    def test_I1_issue_canceled_in_tracker(self):
        self.c.raw_issue(ISSUE)['statusType'] = 'canceled'
        self.blocked(f'{ISSUE}: issue canceled, not completed')

    def test_I2_required_issue_absent(self):
        self.c.backlog = [x for x in self.c.backlog if x['id'] != ISSUE]
        self.blocked(f'{ISSUE}: unknown issue')

    def test_I3_evidence_for_another_issue(self):
        self.c.evidence = {'SNL-13': self.c.evidence[ISSUE]}
        self.blocked(f'{ISSUE}: gate unit not passed')

    def test_I4_no_required_issues(self):
        self.c.required = []; self.blocked('no required issues declared')

    # ---- P: pull request / merge ---------------------------------------------------------------------------------------------
    def test_P1_pr_not_merged(self):
        self.c.raw_pr(12)['state'] = 'OPEN'; self.blocked(f'{ISSUE}: no merged pull request explicitly closes it')

    def test_P2_pr_links_another_issue(self):
        pr = self.c.raw_pr(12); pr.update(title='SNL-11 wallet screen', body='SNL-11', headRefName='codex/snl-11')
        self.blocked(f'{ISSUE}: no merged pull request explicitly closes it')

    def test_P3_export_without_merge_commit(self):
        del self.c.raw_pr(12)['mergeCommit']; self.blocked(f'{ISSUE}: PR o/r#12: merge commit not in snapshot as a full SHA')

    def test_P4_merge_commit_not_in_target(self):
        self.c.raw_pr(12)['mergeCommit'] = {'oid': self.outside}
        self.blocked(f'{ISSUE}: PR o/r#12: merge commit {self.outside} not contained in target revision')

    def test_P5_merge_commit_unknown_object(self):
        self.c.raw_pr(12)['mergeCommit'] = {'oid': 'f' * 40}; self.blocked(f'{ISSUE}: PR o/r#12: merge ancestry check failed')

    def test_P6_merge_commit_short(self):
        self.c.raw_pr(12)['mergeCommit'] = {'oid': self.merge[:12]}; self.blocked(f'{ISSUE}: PR o/r#12: merge commit not in snapshot as a full SHA')

    def test_P7_repository_path_missing(self):
        self.c.repositories = {}; self.blocked(f'{ISSUE}: PR o/r#12: repository path not in snapshot, merge ancestry not verifiable')

    def test_P8_second_merged_pr_outside_target(self):
        self.c.prs.append({**self.c.raw_pr(12), 'number': 98, 'mergeCommit': {'oid': self.outside}})
        self.blocked(f'{ISSUE}: PR o/r#98: merge commit {self.outside} not contained in target revision')

    # ---- R: target revision ----------------------------------------------------------------------------------------------------
    def test_R1_revision_missing(self):
        self.c.revision = None; self.blocked('target revision not declared')

    def test_R2_revision_mutable_or_short(self):
        for rev in ('main', 'HEAD', self.target[:12], self.target.upper()):
            self.c.revision = rev; self.blocked('target revision is not an immutable full commit SHA')

    def test_R3_revision_absent_from_repo(self):
        self.rebind('e' * 40); self.blocked(f'{ISSUE}: PR o/r#12: target revision not found in o/r')

    def test_R4_revision_swapped_to_unmerged_line(self):
        self.rebind(self.outside)
        self.blocked(f'{ISSUE}: PR o/r#12: merge commit {self.merge} not contained in target revision')

    # ---- C: CI -------------------------------------------------------------------------------------------------------------------
    def test_C1_inventory_missing(self):
        self.c.required_checks = None; self.blocked('required CI checks not declared (explicit inventory needed)')

    def test_C2_required_check_missing(self):
        self.c.ci = self.c.ci[:1]; self.blocked('ci lint: no run on target revision')

    def test_C3_check_only_on_other_sha(self):
        self.c.ci[1]['sha'] = self.outside; self.blocked('ci lint: no run on target revision')

    def test_C4_pass_elsewhere_does_not_mask_failure(self):
        self.c.ci += [{'name': 'unit', 'status': 'fail', 'at': '2026-11-30T13:00:00Z', 'sha': self.target},
                      {'name': 'unit', 'status': 'pass', 'at': '2026-11-30T14:00:00Z', 'sha': self.outside}]
        self.blocked('ci unit: fail')

    def test_C5_invalid_timestamp(self):
        for at in ('yesterday', '2026-13-01T00:00:00Z', True, None, float('nan')):
            self.c.ci[1]['at'] = at; self.blocked('ci entry 1: timestamp invalid or without UTC offset')

    def test_C6_naive_timestamp(self):
        self.c.ci[1]['at'] = '2026-11-30T12:01:00'; self.blocked('ci entry 1: timestamp invalid or without UTC offset')

    def test_C7_offsets_order_chronologically(self):
        # 10:00-03:00 == 13:00Z, after 12:30Z even though it sorts first as text
        self.c.ci.append({'name': 'unit', 'status': 'fail', 'at': '2026-11-30T10:00:00-03:00', 'sha': self.target})
        self.c.ci.append({'name': 'unit', 'status': 'pass', 'at': '2026-11-30T12:30:00Z', 'sha': self.target})
        self.blocked('ci unit: fail')
        self.c.ci[-1]['at'] = '2026-11-30T13:00:01Z'
        self.assertTrue(self.c.run()['ready'])

    def test_C8_same_instant_conflict(self):
        self.c.ci.append({'name': 'unit', 'status': 'fail', 'at': '2026-11-30T09:00:00-03:00', 'sha': self.target})
        self.blocked('ci unit: conflicting runs at the same time on target revision')

    def test_C9_unrequired_check_failing_on_target(self):
        self.c.ci.append({'name': 'docs', 'status': 'fail', 'at': '2026-11-30T12:05:00Z', 'sha': self.target})
        self.blocked('ci docs (not required): fail')

    def test_C11_out_of_range_timestamps(self):
        for at in (10 ** 400, -10 ** 400, '9999-12-31T23:59:59-23:59', '0001-01-01T00:00:00+23:59', 1e308 * 10):
            with self.subTest(at=str(at)[:30]):
                self.c.ci[1]['at'] = at
                self.blocked('ci entry 1: timestamp invalid or without UTC offset')
                self.assertEqual(p.regressions(self.c.ci), [])
                self.assertFalse(p.health_report(self.c.build()[1], self.c.ci)['release']['ready'])

    def test_C10_ci_absent_or_malformed(self):
        self.c.ci = []; self.blocked('no CI results')
        self.c.ci = {'unit': 'pass'}; self.blocked('ci: history is not a list')
        self.c.ci = ['x']; self.blocked('ci entry 0: malformed (needs name, status, at)')

    # ---- G: quality gates ------------------------------------------------------------------------------------------------------
    def test_G1_gate_missing(self):
        self.c.evidence = {ISSUE: {'gates': {}}}; self.blocked(f'{ISSUE}: gate unit not passed')

    def test_G2_gate_on_other_revision(self):
        self.c.evidence[ISSUE]['gates']['unit']['revision'] = self.outside; self.blocked(f'{ISSUE}: gate unit passed on another revision')

    def test_G3_legacy_unbound_gate(self):
        self.c.evidence[ISSUE]['gates']['unit'] = 'pass'; self.blocked(f'{ISSUE}: gate unit not bound to a revision')

    def test_G4_weaker_declared_profile_does_not_drop_gates(self):
        self.c.evidence = {ISSUE: {'profile': 'contract_only', 'gates': {'contract': {'status': 'pass', 'revision': self.target}}}}
        self.blocked(f'{ISSUE}: gate unit not passed')

    def test_G5_stronger_declared_profile_adds_gates(self):
        self.c.evidence[ISSUE]['profile'] = 'integration'; self.blocked(f'{ISSUE}: gate integration not passed')

    def test_G6_unknown_declared_profile(self):
        self.c.evidence[ISSUE]['profile'] = 'made_up'; self.blocked(f"{ISSUE}: declared quality profile 'made_up' unknown")

    def test_G7_caller_booleans_are_not_evidence(self):
        self.c.raw_issue(ISSUE)['statusType'] = 'started'; self.c.raw_pr(12)['state'] = 'OPEN'
        self.c.after_analysis = lambda a: next(r for r in a['readiness'] if r['id'] == ISSUE).update(status='closed')
        self.c.evidence[ISSUE].update(completed=True, merged=True, revision=self.target)
        self.blocked(f"{ISSUE}: snapshot state 'started' is not completed", f'{ISSUE}: no merged pull request explicitly closes it')

    # ---- U: record uniqueness in the (digest-matching) snapshot -------------------------------------------------------------
    def test_U1_duplicate_issue_canceled_then_completed(self):
        i = self.c.raw_issue(ISSUE); self.c.backlog = [{**i, 'statusType': 'canceled'}] + self.c.backlog
        self.blocked(f"snapshot has duplicate issue id {ISSUE.casefold()!r}")

    def test_U2_duplicate_issue_completed_then_canceled(self):
        i = self.c.raw_issue(ISSUE); self.c.backlog = self.c.backlog + [{**i, 'statusType': 'canceled'}]
        self.blocked(f"snapshot has duplicate issue id {ISSUE.casefold()!r}")

    def test_U3_duplicate_issue_id_differs_only_in_case(self):
        i = self.c.raw_issue(ISSUE); self.c.backlog = self.c.backlog + [{**i, 'id': ISSUE.lower(), 'statusType': 'canceled'}]
        self.blocked(f"snapshot has duplicate issue id {ISSUE.casefold()!r}")

    def test_U4_duplicate_pr_merged_and_open(self):
        self.c.prs.append({**self.c.raw_pr(12), 'state': 'OPEN', 'mergeCommit': None})
        self.blocked('snapshot has duplicate pull request o/r#12')

    def test_U5_duplicate_pr_number_as_text(self):
        # build_snapshot cannot even sort int/str numbers, so a hand-made snapshot is analysed directly (digest matches)
        snap, _ = self.c.build()
        snap['pull_requests'].append({**next(x for x in snap['pull_requests'] if x['number'] == 12), 'number': '12', 'state': 'closed'})
        a = json.loads(json.dumps(pipeline.analyze(snap, adapters.load_json(FX / 'context.json'))))
        r = p.release_readiness(a, [ISSUE], self.c.ci, self.c.evidence, self.target, snap, self.c.required_checks)
        self.assertFalse(r['ready']); self.assertIn("snapshot pull request malformed: PR o/r#'12': number is not a positive integer", r['reasons'])
        self.assertEqual(p.snapshot_uniqueness(snap), ['snapshot has duplicate pull request o/r#12'])  # also a duplicate by text

    def test_U6_same_number_in_other_repo_is_distinct(self):
        snap, a = self.c.build()
        other = copy.deepcopy(snap); other['pull_requests'].append({**next(x for x in snap['pull_requests'] if x['number'] == 12), 'repo': 'o/other'})
        self.assertEqual(p.snapshot_uniqueness(other), [])
        self.assertEqual(p.snapshot_uniqueness(snap), [])

    # ---- L: explicit implementation link (PR -> issue) --------------------------------------------------------------------------
    def link_body(self, body, title='Wallet screen', branch='codex/wallet'):
        self.c.raw_pr(12).update(body=body, title=title, headRefName=branch)

    def test_L1_casual_negative_mention_is_not_a_link(self):
        self.link_body('Does not implement SNL-12')
        self.blocked(f'{ISSUE}: no merged pull request explicitly closes it (only mentioned)')

    def test_L2_keyword_mid_sentence_is_not_a_link(self):
        self.link_body('This does not fix SNL-12; see follow-up.')
        self.blocked(f'{ISSUE}: no merged pull request explicitly closes it (only mentioned)')

    def test_L3_title_or_branch_reference_is_not_a_link(self):
        self.link_body('Wallet work', title='SNL-12 wallet screen', branch='codex/snl-12-wallet')
        self.blocked(f'{ISSUE}: no merged pull request explicitly closes it (only mentioned)')

    def test_L4_closing_a_longer_id_does_not_link_its_prefix(self):
        self.link_body('Closes SNL-123')
        r = self.blocked(f'{ISSUE}: no merged pull request explicitly closes it')
        self.assertEqual(contracts.closes_refs('Closes SNL-123'), ['SNL-123'])

    def test_L5_explicit_closing_forms_link(self):
        for body in ('Closes SNL-12', 'fixes: SNL-13, SNL-12', '- Resolved SNL-12 and SNL-13', '> FIXED SNL-12'):
            self.link_body(body); self.assertTrue(self.c.run()['ready'], body)
        self.assertEqual(contracts.closes_refs('Closes SNL-12\nDoes not fix SNL-13'), ['SNL-12'])

    # ---- T: object types ------------------------------------------------------------------------------------------------------------
    def test_T1_target_is_annotated_tag(self):
        git(self.repo, 'tag', '-a', '-f', 'rel-target', self.target, '-m', 'release')
        tag = git(self.repo, 'rev-parse', 'rel-target')
        self.assertNotEqual(tag, self.target)
        self.rebind(tag); self.blocked(f'{ISSUE}: PR o/r#12: target revision is a tag, not a commit')

    def test_T2_merge_commit_is_annotated_tag(self):
        git(self.repo, 'tag', '-a', '-f', 'merge-tag', self.merge, '-m', 'merge')
        tag = git(self.repo, 'rev-parse', 'merge-tag')
        self.c.raw_pr(12)['mergeCommit'] = {'oid': tag}
        self.blocked(f'{ISSUE}: PR o/r#12: merge commit {tag} is a tag, not a commit')

    def test_T3_target_is_a_tree(self):
        tree = git(self.repo, 'rev-parse', self.target + '^{tree}')
        self.rebind(tree); self.blocked(f'{ISSUE}: PR o/r#12: target revision is a tree, not a commit')

    # ---- F: canonical snapshot shape (one class: wrong types never raise and never link) ----------------------------------------
    def shaped(self, mutate):
        """Analyse a hand-mutated snapshot so the digest matches; only the shape guard stands between it and a decision."""
        snap, _ = self.c.build(); mutate(snap)
        try: a = json.loads(json.dumps(pipeline.analyze(snap, adapters.load_json(FX / 'context.json'))))
        except Exception: _, a = self.c.build(); a = {**a, 'snapshot_digest': contracts.snapshot_digest(snap)}  # analyze itself rejects it
        return p.release_readiness(a, [ISSUE], self.c.ci, self.c.evidence, self.target, snap, self.c.required_checks)

    def test_F1_malformed_pr_and_issue_records(self):
        def pr(s): return next(x for x in s['pull_requests'] if x['number'] == 12)
        def issue(s): return next(x for x in s['issues'] if x['id'] == ISSUE)
        cases = {
            'repo list': lambda s: pr(s).update(repo=['o/r']),
            'repo empty': lambda s: pr(s).update(repo=''),
            'number dict': lambda s: pr(s).update(number={}),
            'number bool': lambda s: pr(s).update(number=True),
            'number zero': lambda s: pr(s).update(number=0),
            'issue_refs dict': lambda s: pr(s).update(issue_refs={'SNL-12': 1}),
            'issue_refs string': lambda s: pr(s).update(issue_refs='SNL-123'),
            'closes dict': lambda s: pr(s).update(closes={'SNL-12': 1}),
            'closes string': lambda s: pr(s).update(closes='SNL-123'),
            'closes lower-case id': lambda s: pr(s).update(closes=['snl-12']),
            'pr not object': lambda s: s['pull_requests'].append('SNL-12'),
            'prs dict': lambda s: s.update(pull_requests={'12': 'merged'}),
            'issue id int': lambda s: issue(s).update(id=12),
            'issue state list': lambda s: issue(s).update(state_type=['completed']),
            'issues string': lambda s: s.update(issues='SNL-12'),
            'repositories list': lambda s: s.update(repositories=[str(self.repo)]),
            'repository path list': lambda s: s.update(repositories={'o/r': {'path': [str(self.repo)]}}),
        }
        for name, mutate in cases.items():
            with self.subTest(name):
                r = self.shaped(mutate)  # must not raise
                self.assertFalse(r['ready'], name)
                self.assertTrue(any(x.startswith('snapshot ') for x in r['reasons']), (name, r['reasons']))

    def test_F2_canonical_snapshot_passes_shape(self):
        snap, _ = self.c.build(); self.assertEqual(p.snapshot_shape(snap), [])

    # ---- X: robustness -----------------------------------------------------------------------------------------------------------
    def test_X1_malformed_inputs_never_raise(self):
        snap, a = self.c.build()
        for args in ((a, ISSUE, self.c.ci, None), (a, [ISSUE], self.c.ci, ['x']), ([], [ISSUE], self.c.ci, None), ({'readiness': 'x'}, [ISSUE], [], None)):
            r = p.release_readiness(*args, self.target, snap, ['unit'])
            self.assertFalse(r['ready'])
        self.assertEqual(p.regressions([{'name': 'u', 'status': 'fail'}, 'x', {'name': 'u', 'status': 'fail', 'at': 'bad'}]), [])

    def test_X2_cli_unreadable_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / 'bad').write_text('{'); snap, a = self.c.build(); (d / 'a.json').write_text(json.dumps(a))
            run = lambda *x: subprocess.run([sys.executable, str(ROOT / 'proactive.py'), *map(str, x)], capture_output=True, text=True)
            r = run(d / 'bad', '--revision', self.target); self.assertEqual(r.returncode, 1); self.assertNotIn('Traceback', r.stderr)
            self.assertFalse(json.loads(r.stdout)['release']['ready'])
            r = run(d / 'a.json', '--snapshot', d / 'bad', '--revision', self.target, '--required-check', 'unit', '--release-required', ISSUE)
            rel = json.loads(r.stdout)['release']; self.assertFalse(rel['ready']); self.assertIn('snapshot unreadable: JSONDecodeError', rel['reasons'])


if __name__ == '__main__': unittest.main()
