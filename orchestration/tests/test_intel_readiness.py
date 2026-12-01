import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from intel import adapters, contracts, graph, readiness, risk

FIX = Path(__file__).resolve().parents[1] / 'intel' / 'fixtures'


def load():
    issues = [contracts.normalize_issue(r) for r in adapters.load_linear_export(FIX / 'backlog.json')]
    prs = [contracts.normalize_pr(p, 'o/r') for p in json.loads((FIX / 'prs.json').read_text())]
    return issues, prs, json.loads((FIX / 'context.json').read_text())


def classify(iid, mutate=None, ctx_mutate=None):
    issues, prs, ctx = load()
    if mutate: mutate({i['id']: i for i in issues}[iid])
    if ctx_mutate: ctx_mutate(ctx)
    ib = {i['id']: i for i in issues}
    rep = graph.analyze(issues)
    gates = risk.assess(ib[iid])['gates']
    return readiness.classify(ib[iid], ib, rep, ctx, gates, prs)


def codes(r): return {x['code'] for x in r['reasons']}


class ReadinessTests(unittest.TestCase):
    def test_fixture_classification_covers_all_statuses(self):
        got = {i: classify(i)['status'] for i in ('SNL-1', 'SNL-2', 'SNL-3', 'SNL-4', 'SNL-5', 'SNL-6', 'SNL-8', 'SNL-9', 'SNL-10')}
        self.assertEqual(got, {'SNL-1': 'closed', 'SNL-2': 'in_progress', 'SNL-3': 'ready', 'SNL-4': 'blocked', 'SNL-5': 'needs_refinement',
                               'SNL-6': 'blocked', 'SNL-8': 'ready', 'SNL-9': 'blocked', 'SNL-10': 'ready'})

    def test_fully_specified_unblocked_issue_is_ready(self):
        r = classify('SNL-10'); self.assertEqual(r['status'], 'ready'); self.assertEqual(r['reasons'], [])

    def test_open_dependency_blocks(self):
        r = classify('SNL-4'); self.assertEqual(r['status'], 'blocked'); self.assertIn('dependency_open', codes(r))

    def test_done_dependency_does_not_block(self):
        self.assertNotIn('dependency_open', codes(classify('SNL-3')))

    def test_cycle_blocks_both(self):
        self.assertIn('dependency_cycle', codes(classify('SNL-6'))); self.assertIn('dependency_cycle', codes(classify('SNL-7')))

    def test_missing_relations_block_instead_of_passing(self):
        r = classify('SNL-9'); self.assertEqual(r['status'], 'blocked'); self.assertIn('relations_unknown', codes(r))

    def test_missing_authorization_blocks_and_denied_is_distinct(self):
        r = classify('SNL-10', ctx_mutate=lambda c: c['authorizations'].pop('SNL-10'))
        self.assertEqual((r['status'], codes(r)), ('blocked', {'authorization_unknown'}))
        r = classify('SNL-10', ctx_mutate=lambda c: c['authorizations'].update({'SNL-10': False}))
        self.assertEqual(codes(r), {'authorization_denied'})

    def test_missing_workspace_info_blocks(self):
        r = classify('SNL-10', ctx_mutate=lambda c: c['workspaces'].clear()); self.assertEqual(codes(r), {'workspace_unknown'})
        r = classify('SNL-10', ctx_mutate=lambda c: c['workspaces']['docs'].update(available=False)); self.assertEqual(codes(r), {'workspace_unavailable'})

    def test_no_declared_repo_blocks(self):
        r = classify('SNL-10', mutate=lambda i: i.update(repos=[])); self.assertEqual(codes(r), {'workspace_unknown'})

    def test_unknown_gate_availability_blocks(self):
        r = classify('SNL-10', ctx_mutate=lambda c: c.pop('available_gates')); self.assertEqual(codes(r), {'gate_availability_unknown'})
        r = classify('SNL-10', ctx_mutate=lambda c: c.update(available_gates=[])); self.assertEqual(codes(r), {'gate_unavailable'})

    def test_truncated_description_blocks_rather_than_refines(self):
        r = classify('SNL-10', mutate=lambda i: i.update(description_truncated=True)); self.assertEqual((r['status'], codes(r)), ('blocked', {'description_truncated'}))

    def test_truncated_description_does_not_fake_missing_acceptance(self):
        r = classify('SNL-5', mutate=lambda i: i.update(description_truncated=True))
        self.assertEqual(r['status'], 'blocked'); self.assertIn('description_truncated', codes(r)); self.assertNotIn('no_acceptance_criteria', codes(r))

    def test_ownership_claim_conflicts(self):
        claim = {'role': 'executor', 'scope': 'docs/runbook', 'agent': 'other-agent'}
        r = classify('SNL-10', ctx_mutate=lambda c: c['claims'].append(claim)); self.assertEqual(codes(r), {'ownership_conflict'})
        sub = {'role': 'executor', 'scope': 'docs', 'agent': 'other-agent'}
        r = classify('SNL-10', ctx_mutate=lambda c: c['claims'].append(sub)); self.assertEqual(codes(r), {'ownership_conflict'})
        own = {'role': 'executor', 'scope': 'unrelated/path', 'agent': 'other-agent'}
        self.assertEqual(classify('SNL-10', ctx_mutate=lambda c: c['claims'].append(own))['status'], 'ready')

    def test_scope_shared_with_started_issue_conflicts(self):
        r = classify('SNL-10', mutate=lambda i: i.update(scope=['presentation/app/booking']))
        self.assertEqual(r['status'], 'ready')
        issues, prs, ctx = load()
        ib = {i['id']: i for i in issues}
        ib['SNL-2']['scope'] = ['docs/runbook']
        r = readiness.classify(ib['SNL-10'], ib, graph.analyze(list(ib.values())), ctx, ['contract'], prs)
        self.assertIn('ownership_conflict', codes(r))

    def test_refinement_wins_over_blocked_and_keeps_blockers_as_warnings(self):
        r = classify('SNL-5'); self.assertEqual(r['status'], 'needs_refinement')
        self.assertIn('no_acceptance_criteria', codes(r)); self.assertTrue(r['warnings'])

    def test_started_issue_is_in_progress_and_open_pr_implies_it(self):
        self.assertEqual(classify('SNL-2')['status'], 'in_progress')
        issues, prs, ctx = load(); ib = {i['id']: i for i in issues}; ib['SNL-10']['state_type'] = 'unstarted'
        prs.append({'repo': 'o/r', 'number': 99, 'issue_refs': ['SNL-10'], 'state': 'open'})
        self.assertEqual(readiness.classify(ib['SNL-10'], ib, graph.analyze(issues), ctx, [], prs)['status'], 'in_progress')

    def test_closed_pr_does_not_imply_in_progress(self):
        issues, prs, ctx = load(); ib = {i['id']: i for i in issues}
        prs.append({'repo': 'o/r', 'number': 99, 'issue_refs': ['SNL-10'], 'state': 'closed'})
        self.assertEqual(readiness.classify(ib['SNL-10'], ib, graph.analyze(issues), ctx, ['contract'], prs)['status'], 'ready')

    def test_canceled_dependency_blocks(self):
        issues, prs, ctx = load(); ib = {i['id']: i for i in issues}; ib['SNL-1']['state_type'] = 'canceled'
        self.assertIn('dependency_canceled', codes(readiness.classify(ib['SNL-3'], ib, graph.analyze(issues), ctx, [], prs)))

    def test_hypothesis_never_blocks(self):
        self.assertTrue(graph.analyze(load()[0])['hypotheses'])
        self.assertEqual(classify('SNL-10')['status'], 'ready')


class RiskTests(unittest.TestCase):
    def assess(self, iid, **over):
        i = {x['id']: x for x in load()[0]}[iid]; i.update(over); return risk.assess(i)

    def test_payments_credits_are_high_risk_with_independent_review(self):
        a = self.assess('SNL-4'); self.assertEqual(a['risk']['level'], 'high'); self.assertIn('independent_review', a['gates'])
        self.assertIn('high-risk: money_or_credits', a['risk']['signals'])

    def test_risk_and_complexity_are_independent(self):
        a = self.assess('SNL-4'); self.assertEqual(a['risk']['level'], 'high'); self.assertEqual(a['complexity']['level'], 'low')
        b = self.assess('SNL-10', acceptance_criteria=[f'c{n}' for n in range(8)], scope=['a', 'b', 'c']); self.assertEqual(b['risk']['level'], 'low'); self.assertEqual(b['complexity']['level'], 'high')

    def test_docs_only_is_contract_profile(self):
        a = self.assess('SNL-10'); self.assertEqual((a['risk']['level'], a['gates']), ('low', ['contract']))

    def test_cross_service_gates_when_two_repos(self):
        a = self.assess('SNL-10', repos=['core', 'flutter'])
        self.assertTrue({'core_e2e', 'client_e2e'} <= set(a['gates'])); self.assertEqual(a['risk']['level'], 'medium')

    def test_user_visible_flow_needs_e2e(self):
        a = self.assess('SNL-10', text='Update the profile screen layout'); self.assertEqual(a['risk']['profiles'], ['user_journey']); self.assertIn('e2e', a['gates'])
        self.assertEqual(self.assess('SNL-8')['risk']['level'], 'high')  # reschedule is scheduling: high risk beats user-visible

    def test_under_specified_issue_is_unknown_not_low(self):
        a = self.assess('SNL-5'); self.assertEqual((a['risk']['level'], a['complexity']['level']), ('unknown', 'unknown'))
        self.assertTrue(a['risk']['provisional'])

    def test_spec_required_gates_are_added_never_dropped(self):
        a = self.assess('SNL-10', text='Run Core E2E and an independent review before closing')
        self.assertTrue({'core_e2e', 'independent_review'} <= set(a['gates'])); self.assertIn('contract', a['gates'])
        self.assertEqual(a['spec_required_gates'], ['core_e2e', 'e2e', 'independent_review'])

    def test_gates_are_independent_of_complexity(self):
        base = self.assess('SNL-4')
        for lvl in ('low', 'high'):
            ac = ['x'] if lvl == 'low' else [f'c{n}' for n in range(9)]
            self.assertEqual(self.assess('SNL-4', acceptance_criteria=ac)['gates'], base['gates'])

    def test_select_gates_is_union_of_profiles(self):
        g = risk.select_gates(['high_risk', 'cross_service'])
        self.assertEqual(g['gates'], ['client_e2e', 'core_e2e', 'e2e', 'independent_review', 'integration', 'unit'])


if __name__ == '__main__': unittest.main()

class ContinuityReadinessTests(unittest.TestCase):
    def test_spt82_local_blocker_isolated_but_global_mac_stop_freezes_all(self):
        plan={'version':'1.0','criteria':[{'id':'AC-001','acceptance_index':0,'required':True}],
              'activities':[{'id':'diagnostic','depends_on':[],'criteria':[],'scope':['spt82'],'required':True},
                            {'id':'blocked-build','depends_on':['diagnostic'],'criteria':['AC-001'],'scope':['spt82'],'required':True},
                            {'id':'independent-doc','depends_on':[],'criteria':[],'scope':['docs'],'required':True}]}
        local=readiness.continuity_eligibility(plan,{'local_blockers':[{'activity_id':'blocked-build','reason':'blocked'}]})
        self.assertEqual(local['eligible'],['diagnostic','independent-doc'])
        global_stop=readiness.continuity_eligibility(plan,{'global_blockers':['disk-pressure']})
        self.assertEqual(global_stop['eligible'],[])

    def test_successful_activity_is_not_repeated_on_resume(self):
        plan={'version':'1.0','criteria':[{'id':'AC-001','acceptance_index':0,'required':True}],
              'activities':[{'id':'done','depends_on':[],'criteria':['AC-001'],'scope':['x'],'required':True},
                            {'id':'next','depends_on':['done'],'criteria':['AC-001'],'scope':['x'],'required':True}]}
        got=readiness.continuity_eligibility(plan,{'activities':{'done':'passed'}})
        self.assertEqual(got['eligible'],['next'])

class OperationalCounterproofs(unittest.TestCase):
    def test_spt82_separate_causes_do_not_stop_independent_work(self):
        plan={'version':'1.0','criteria':[{'id':'AC-001','acceptance_index':0,'required':True}],
              'activities':[{'id':'diagnostic','depends_on':[],'criteria':[],'scope':['android','web'],'required':True},
                            {'id':'android-build','depends_on':['diagnostic'],'criteria':['AC-001'],'scope':['android'],'required':True},
                            {'id':'android-e2e','depends_on':['android-build'],'criteria':['AC-001'],'scope':['android'],'required':True},
                            {'id':'web-e2e','depends_on':['diagnostic'],'criteria':['AC-001'],'scope':['web'],'required':True},
                            {'id':'diagnostic-independent','depends_on':[],'criteria':[],'scope':['diag'],'required':True}]}
        state={'activities':{'diagnostic':'passed'},'local_blockers':[{'activity_id':'android-build','reason':'signing missing; build admission is below 10 GiB floor (observed 9.89 GiB)'},{'activity_id':'web-e2e','reason':'browser unavailable'}]}
        got=readiness.continuity_eligibility(plan,state)
        self.assertEqual(got['eligible'],['diagnostic-independent'])
        self.assertEqual(set(got['blocked']),{'android-build','android-e2e','web-e2e'})
        global_stop=readiness.continuity_eligibility(plan,{**state,'global_blockers':['quota stale']})
        self.assertEqual(global_stop['eligible'],[])

    def test_mac_maintenance_fixture_preserves_paths_when_ownership_unknown(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            protected=Path(tmp)/'build'/'sentinel';protected.parent.mkdir();protected.write_bytes(b'keep')
            before=protected.read_bytes()
            plan={'version':'1.0','criteria':[{'id':'AC-001','acceptance_index':0,'required':True}],
                  'activities':[{'id':'destructive-cleanup','depends_on':[],'criteria':['AC-001'],'scope':['build/','.dart_tool/'],'required':True},
                                {'id':'post-clean-check','depends_on':['destructive-cleanup'],'criteria':['AC-001'],'scope':['build/'],'required':True},
                                {'id':'read-only-inventory','depends_on':[],'criteria':[],'scope':['inventory'],'required':True}]}
            blocked=readiness.continuity_eligibility(plan,{'local_blockers':[{'activity_id':'destructive-cleanup','reason':'simctl recording active; ownership unknown'}]})
            self.assertEqual(blocked['eligible'],['read-only-inventory'])
            self.assertEqual(protected.read_bytes(),before)

    def test_uncertain_effect_is_not_replayed_automatically(self):
        plan={'version':'1.0','criteria':[{'id':'AC-001','acceptance_index':0,'required':True}],
              'activities':[{'id':'effect','depends_on':[],'criteria':['AC-001'],'scope':['payment'],'required':True}]}
        got=readiness.continuity_eligibility(plan,{'activities':{'effect':'uncertain'}})
        self.assertEqual(got['eligible'],[])
