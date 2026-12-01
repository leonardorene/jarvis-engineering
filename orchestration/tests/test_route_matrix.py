"""Route admission as one end-to-end contract: canonical mission (v0.5 planner) + operator context (`route-context.schema.json`)
+ provider registry -> `providers.admission` / `jarvis route`. Each test name starts with its row id in ROUTE-ADMISSION.md.
The positive rows prove the unmutated fixture is admitted, so each negative is caused by its single mutation."""
import copy
from datetime import datetime, timedelta, timezone
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e
import jarvis
import providers
from validate import validate

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)


def iso(t): return t.strftime('%Y-%m-%dT%H:%M:%SZ')


def provider(name, now, tier='low', used=10, models=None):
    seen, until = iso(now - timedelta(minutes=5)), iso(now + timedelta(minutes=10))
    s = lambda **k: {'origin': 'telemetry_fresh', 'source_ref': 'traycer:rate-limits', 'checked_at': seen, 'valid_until': until, **k}
    return {'contract_version': '1.0', 'provider': name,
            'auth': {'state': 'authenticated', 'origin': 'telemetry_fresh', 'source_ref': 'traycer:profiles', 'checked_at': seen},
            'availability': s(state='usable'), 'quota': s(state='usable', used_percent=used),
            'routing': {'auto_enabled': True, 'reason': 'test'},
            'models': models or [{'model': name + '-m', 'reasoning': ['low', 'medium', 'high'], 'tier': tier}]}


class Fixture:
    def __init__(self, now=NOW):
        analysis = e2e.pipeline.analyze(*e2e.fixtures(), e2e.NOW)
        issue = analysis['prioritization']['ranking'][0]['id']
        self.now = now
        self.mission = copy.deepcopy(analysis['missions'][issue]['mission'])
        self.mission['complexity']['level'] = 'low'
        self.records = [provider('a', now), provider('b', now, tier='medium')]
        stamp = {'source_ref': 'traycer:agents', 'checked_at': iso(now - timedelta(minutes=5)), 'valid_until': iso(now + timedelta(minutes=10))}
        self.context = {'version': '1.0', 'task_id': self.mission['mission_id'], 'mission_digest': '', 'required_capabilities': ['code_edit'],
                        'ownership': {**stamp, 'claims': []},
                        'candidates': [{**stamp, 'provider': r['provider'], 'model': r['models'][0]['model'], 'agent': 'agent-' + r['provider'],
                                        'capabilities': {'code_edit': True},
                                        'workspace': {'authorized': True, 'permissions': ['read', 'write'], 'scopes': list(self.mission['scope']),
                                                      'worktree': '/wt/' + r['provider']}} for r in self.records]}
        self.rebind()

    def rebind(self):
        if self.mission.get('continuity'):
            for activity in self.mission['continuity']['activities']: activity['scope'] = list(self.mission['scope'])
        self.context['mission_digest'] = providers.mission_digest(self.mission)
        for c in self.context['candidates']: c['workspace']['scopes'] = list(self.mission['scope'])

    def cand(self, provider_name): return next(c for c in self.context['candidates'] if c['provider'] == provider_name)

    def run(self, now=None): return providers.admission(self.records, self.mission, self.context, now or self.now)


class RouteMatrix(unittest.TestCase):
    def setUp(self):
        self.f = Fixture(); self.scope = self.f.mission['scope'][0]

    def admitted(self, prov='a'):
        r = self.f.run(); self.assertEqual(r['decision'], 'admit', r); self.assertEqual(r['candidate']['provider'], prov); return r

    def deferred(self, reason, only=True):
        """Defer whole admission (`only`) or the cheapest candidate, with `reason` as a substring of the rationale."""
        if only: self.f.records = self.f.records[:1]; self.f.context['candidates'] = self.f.context['candidates'][:1]
        r = self.f.run(); self.assertEqual(r['decision'], 'defer', r)
        text = r['why'] + ' | ' + ' | '.join(x['rationale'] for x in r['records'])
        self.assertIn(reason, text); return r

    # ---- positives ----------------------------------------------------------------------------------------------------------
    def test_OK1_lowest_sufficient_tier_admitted_and_record_valid(self):
        r = self.admitted('a')
        self.assertEqual(validate('route', r['route'], NOW), [])
        for rec in r['records']: self.assertEqual(validate('route', rec, NOW), [])
        self.assertEqual(r['mode'], 'normal'); self.assertEqual(r['candidate']['reasoning'], 'low')

    def test_OK2_cli_route_admits_and_records_event(self):
        f = Fixture(datetime.now(timezone.utc))
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for name, data in (('reg', f.records), ('mission', f.mission), ('ctx', f.context)): (d / f'{name}.json').write_text(json.dumps(data))
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = jarvis.main(['--home', str(d / 'home'), 'route', str(d / 'reg.json'), '--mission', str(d / 'mission.json'),
                                    '--context', str(d / 'ctx.json'), '--event-mission', f.mission['mission_id']])
            out = json.loads(buf.getvalue())
            self.assertEqual((code, out['decision'], out['candidate']['provider']), (0, 'admit', 'a'))
            hist = jarvis.routing_history(d / 'home')
            self.assertEqual((hist[-1]['mission'], hist[-1]['decision'], hist[-1]['why']), (f.mission['mission_id'], 'admit', 'lowest sufficient eligible model'))

    def test_OK3_recorded_defer_carries_its_reason(self):
        f = Fixture(datetime.now(timezone.utc)); f.mission['objective'] += ' (edited)'
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for name, data in (('reg', f.records), ('mission', f.mission), ('ctx', f.context)): (d / f'{name}.json').write_text(json.dumps(data))
            with redirect_stdout(io.StringIO()):
                jarvis.main(['--home', str(d / 'home'), 'route', str(d / 'reg.json'), '--mission', str(d / 'mission.json'),
                             '--context', str(d / 'ctx.json'), '--event-mission', f.mission['mission_id']])
            ev = jarvis.routing_history(d / 'home')[-1]
            self.assertEqual(ev['decision'], 'defer'); self.assertIn('mission_digest does not match the mission', ev['why'])

    # ---- B: binding of context to the canonical mission ----------------------------------------------------------------------
    def test_B1_context_absent(self):
        self.assertEqual(providers.admission(self.f.records, self.f.mission, None, NOW)['why'], 'admission context not provided')
        self.assertEqual(jarvis.route(self.f.records)['decision'], 'defer')

    def test_B2_mission_absent_or_invalid(self):
        self.assertEqual(providers.admission(self.f.records, None, self.f.context, NOW)['why'], 'canonical mission not provided')
        bad = dict(self.f.mission); bad.pop('scope')
        self.assertTrue(providers.admission(self.f.records, bad, self.f.context, NOW)['why'].startswith('mission invalid'))

    def test_B3_task_id_mismatch(self):
        self.f.context['task_id'] = 'mission-OTHER'; self.deferred('task_id does not match the mission')

    def test_B4_mission_edited_after_context(self):
        self.f.mission['objective'] += ' (edited)'; self.deferred('mission_digest does not match the mission')

    def test_B5_context_shape(self):
        cases = {'version': lambda c: c.update(version='2.0'), 'extra key': lambda c: c.update(admitted=True),
                 'candidate extra key': lambda c: c['candidates'][0].update(override=True),
                 'workspace extra key': lambda c: c['candidates'][0]['workspace'].update(force=True),
                 'naive time': lambda c: c['ownership'].update(checked_at='2026-11-29T19:15:00'),
                 'claims not list': lambda c: c['ownership'].update(claims={}),
                 'permissions bool': lambda c: c['candidates'][0]['workspace'].update(permissions=True),
                 'missing worktree': lambda c: c['candidates'][0]['workspace'].pop('worktree')}
        for name, mutate in cases.items():
            with self.subTest(name):
                self.setUp(); mutate(self.f.context); self.deferred('route context:')

    def test_B6_unknown_or_duplicate_candidate_observation(self):
        self.f.context['candidates'].append({**copy.deepcopy(self.f.cand('a')), 'model': 'ghost'})
        self.deferred('candidate a/ghost is not in the provider registry', only=False)
        self.setUp(); self.f.context['candidates'].append(copy.deepcopy(self.f.cand('a')))
        self.deferred('duplicate candidate observation', only=False)

    def test_B7_required_capabilities_shape(self):
        self.f.context['required_capabilities'] = []; self.deferred('required_capabilities is empty')
        self.setUp(); self.f.context['required_capabilities'] = ['code_edit', 'code_edit']; self.deferred('duplicate required capability')

    # ---- C: capabilities per candidate ----------------------------------------------------------------------------------------
    def test_C1_unsupported_capability_falls_back_to_next_tier(self):
        self.f.cand('a')['capabilities']['code_edit'] = False; self.admitted('b')

    def test_C2_unknown_capability_defers_that_candidate(self):
        self.f.cand('a')['capabilities']['code_edit'] = None; self.deferred('capabilities unknown or unsupported: code_edit')

    def test_C3_missing_capability_and_non_boolean(self):
        self.f.cand('a')['capabilities'] = {}; self.deferred('capabilities unknown or unsupported')
        self.setUp(); self.f.cand('a')['capabilities']['code_edit'] = 'yes'; self.deferred('capabilities must be true, false or null')

    # ---- W: workspace and permissions ------------------------------------------------------------------------------------------
    def test_W1_workspace_not_authorized(self):
        self.f.cand('a')['workspace']['authorized'] = False; self.deferred('workspace not authorized')

    def test_W2_read_only_permission(self):
        self.f.cand('a')['workspace']['permissions'] = ['read']; self.deferred('read+write permission not granted')

    def test_W3_scopes_differ(self):
        self.f.cand('a')['workspace']['scopes'] = [self.scope, 'other/area']; self.deferred('authorized scopes differ from the mission scopes')

    def test_W4_scope_order_and_spelling_are_not_differences(self):
        self.f.mission['scope'] = ['src/a', 'src/b']; self.f.rebind()
        self.f.cand('a')['workspace']['scopes'] = ['./src/b/', 'src/a']; self.admitted('a')

    def test_W5_glob_scopes_compare_as_full_strings(self):
        self.f.mission['scope'] = ['docs/*']; self.f.rebind()
        for auth in ('docs/[a]', 'docs/?', 'docs/*.md', 'docs/**'):
            with self.subTest(auth):
                self.f.cand('a')['workspace']['scopes'] = [auth]; self.deferred('authorized scopes differ from the mission scopes')
        self.f.cand('a')['workspace']['scopes'] = ['./docs//*']; self.admitted('a')

    # ---- O: ownership claims (scopes and worktree) -----------------------------------------------------------------------------
    def claim(self, scope, agent='other', **k): self.f.context['ownership']['claims'].append({'agent': agent, 'scope': scope, **k})

    def test_O1_other_agent_claims_the_same_scope(self):
        self.claim(self.scope); self.deferred(f'overlaps a claim by other')

    def test_O2_nested_paths_overlap_both_ways(self):
        self.claim(self.scope + '/sub'); self.deferred('overlaps a claim by other')
        self.setUp(); self.claim(self.scope.rsplit('/', 1)[0]); self.deferred('overlaps a claim by other')

    def test_O3_glob_scopes_overlap(self):
        self.f.mission['scope'] = ['docs/*']; self.f.rebind(); self.claim('docs/runbook'); self.deferred('overlaps a claim by other')
        self.setUp(); self.claim(self.scope.rsplit('/', 1)[0] + '/**'); self.deferred('overlaps a claim by other')
        self.setUp(); self.claim('*'); self.deferred('overlaps a claim by other')

    def test_O4_spelling_variants_overlap(self):
        for variant in ('./' + self.scope, self.scope.upper(), self.scope + '/', self.scope.replace('/', '//')):
            with self.subTest(variant):
                self.setUp(); self.claim(variant); self.deferred('overlaps a claim by other')

    def test_O5_disjoint_or_sibling_claims_of_any_agent_admit(self):
        self.claim('unrelated/area', agent='agent-a'); self.claim('unrelated/area'); self.claim(self.scope + 's', agent='agent-a')
        self.admitted('a')

    def test_O12_declared_identity_never_exempts_a_claim(self):
        # CP1 scope spoof / CP3 own claim: candidate a declares agent-a, the claim holder's agent
        self.claim(self.scope, agent='agent-a'); self.deferred('overlaps a claim by agent-a')
        # CP2 worktree spoof
        self.setUp(); self.claim('unrelated/area', agent='agent-a', worktree=self.f.cand('a')['workspace']['worktree'])
        self.deferred('worktree claimed by agent-a')
        # spoof with a different declared agent still blocks
        self.setUp(); self.f.cand('a')['agent'] = 'other'; self.claim(self.scope); self.deferred('overlaps a claim by other')

    def test_O14_declared_agent_does_not_change_the_result(self):
        base = self.f.run()
        for name in ('agent-b', 'other', 'x' * 40):
            with self.subTest(name):
                for c in self.f.context['candidates']: c['agent'] = name
                self.assertEqual(self.f.run(), base)

    def test_O13_cooperative_transfer_after_release(self):
        self.claim(self.scope, agent='agent-a', worktree=self.f.cand('a')['workspace']['worktree']); self.deferred('overlaps a claim by agent-a')
        self.f.context['ownership']['claims'].clear(); self.admitted('a')  # claim released, context updated

    def test_O6_worktree_claimed_by_another_agent(self):
        self.claim('unrelated/area', worktree='/wt/a/'); self.deferred('worktree claimed by other')

    def test_O8_absolute_claim_overlaps_relative_scope(self):
        self.claim('/' + self.scope); self.deferred('overlaps a claim by other')

    def test_O9_dot_dot_claim_overlaps_after_normalization(self):
        head, tail = self.scope.split('/', 1)
        self.claim(f'{head}/x/../{tail}'); self.deferred('overlaps a claim by other')

    def test_O10_worktree_spelling_variants_collide(self):
        for wt in ('/wt/./a', '/wt//a', '/wt/b/../a', '/WT/A'):
            with self.subTest(wt):
                self.setUp(); self.claim('unrelated/area', worktree=wt); self.deferred('worktree claimed by other')

    def test_O11_scope_escaping_the_repository_fails_closed(self):
        self.claim('../elsewhere'); self.deferred('overlaps a claim by other')

    def test_O7_ownership_observation_stale_or_future(self):
        self.f.context['ownership']['valid_until'] = iso(NOW - timedelta(minutes=1)); self.deferred('ownership observation not fresh')
        self.setUp(); self.f.context['ownership']['checked_at'] = iso(NOW + timedelta(minutes=1)); self.deferred('ownership observation not fresh')

    # ---- P: provider auth, availability, quota, reserve ------------------------------------------------------------------------
    def test_P1_auth_state_and_origin(self):
        self.f.records[0]['auth'].update(state='unauthenticated'); self.deferred('not authenticated')
        self.setUp(); self.f.records[0]['auth'].update(origin='telemetry_cached'); self.deferred('authentication not freshly observed')

    def test_P2_auth_stale_or_future(self):
        self.f.records[0]['auth']['checked_at'] = '2026-01-01T00:00:00Z'; self.deferred('authentication observation older than the quota freshness window')
        self.setUp(); self.f.records[0]['auth']['checked_at'] = iso(NOW + timedelta(minutes=1)); self.deferred('authentication not freshly observed')

    def test_P3_availability(self):
        self.f.records[0]['availability']['state'] = 'unavailable'; self.deferred('availability: not usable')
        self.setUp(); self.f.records[0]['availability']['checked_at'] = iso(NOW + timedelta(minutes=1)); self.deferred('availability: observation not fresh')

    def test_P4_quota_reserve_boundary(self):
        self.f.records[0]['quota']['used_percent'] = 80; self.admitted('a')
        self.setUp(); self.f.records[0]['quota']['used_percent'] = 81; self.deferred('inside the operational reserve')
        self.setUp(); self.f.records[0]['quota']['state'] = 'exhausted'; self.deferred('quota: exhausted')

    def test_P5_quota_cached_or_expired(self):
        self.f.records[0]['quota']['origin'] = 'telemetry_cached'; self.deferred('quota: observation not fresh')
        self.setUp(); self.f.records[0]['quota']['valid_until'] = iso(NOW - timedelta(minutes=1)); self.deferred('quota: observation not fresh')

    def test_P6_auto_routing_disabled(self):
        self.f.records[0]['routing']['auto_enabled'] = False; self.deferred('not enabled for automatic routing')

    # ---- T: candidate observation time ---------------------------------------------------------------------------------------
    def test_T1_candidate_observation_future_or_expired(self):
        self.f.cand('a')['checked_at'] = iso(NOW + timedelta(minutes=1)); r = self.deferred('candidate observation not fresh')
        self.assertFalse(r['records'][0]['workspace_authorized']); self.assertFalse(r['records'][0]['capabilities_supported'])
        self.setUp(); self.f.cand('a')['valid_until'] = iso(NOW - timedelta(seconds=1)); self.deferred('candidate observation not fresh')

    def test_T2_no_observation_for_candidate(self):
        self.f.context['candidates'] = [self.f.cand('b')]; r = self.f.run()
        self.assertEqual(r['candidate']['provider'], 'b'); self.assertIn('no candidate observation', r['records'][0]['rationale'])

    def test_T3_naive_clock_refused(self):
        self.assertEqual(self.f.run(now=NOW.replace(tzinfo=None))['why'], 'admission time must be timezone-aware')

    # ---- R: registry, tier and reasoning ---------------------------------------------------------------------------------------
    def test_R1_duplicate_models_or_providers(self):
        self.f.records[0]['models'].append({'model': 'a-m', 'reasoning': ['high'], 'tier': 'high'}); self.deferred('duplicate models', only=False)
        self.setUp(); self.f.records.append(provider('a', NOW)); self.deferred('duplicate providers', only=False)

    def test_R2_mission_complexity_sets_the_tier(self):
        self.f.mission['complexity']['level'] = 'medium'; self.f.rebind(); r = self.admitted('b')
        self.assertEqual(r['candidate']['reasoning'], 'medium')
        self.setUp(); self.f.mission['complexity']['level'] = 'high'; self.f.rebind(); self.deferred('no model of a sufficient tier', only=False)

    def test_R3_reasoning_level_unavailable(self):
        self.f.mission['complexity']['level'] = 'medium'; self.f.rebind()
        self.f.records[1]['models'][0]['reasoning'] = ['low']; self.deferred('reasoning level unavailable', only=False)

    def test_R4_deterministic_order(self):
        self.f.records.insert(0, provider('c', NOW)); self.f.context['candidates'].append({**copy.deepcopy(self.f.cand('a')), 'provider': 'c', 'model': 'c-m', 'agent': 'agent-c'})
        self.f.cand('c')['workspace']['worktree'] = '/wt/c'
        self.assertEqual(self.f.run()['candidate']['provider'], 'a')  # same tier: provider name order

    def test_R5_invalid_registry_record_blocks(self):
        bad = copy.deepcopy(self.f.records); bad[0]['quota']['state'] = 'available'
        self.assertEqual(jarvis.route(bad, mission=self.f.mission, context=self.f.context)['decision'], 'invalid_registry')

    # ---- X: CLI robustness ----------------------------------------------------------------------------------------------------
    def test_X1_cli_unreadable_inputs_and_event_mismatch(self):
        f = Fixture(datetime.now(timezone.utc))
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / 'bad').write_text('{')
            for name, data in (('reg', f.records), ('mission', f.mission), ('ctx', f.context)): (d / f'{name}.json').write_text(json.dumps(data))
            def run(*args):
                buf = io.StringIO()
                with redirect_stdout(buf): code = jarvis.main(['--home', str(d / 'h'), 'route', *map(str, args)])
                return code, json.loads(buf.getvalue())
            code, out = run(d / 'reg.json', '--mission', d / 'bad', '--context', d / 'ctx.json')
            self.assertEqual((code, out['decision']), (0, 'defer')); self.assertIn('mission unreadable: JSONDecodeError', out['why'])
            code, out = run(d / 'reg.json', '--mission', d / 'mission.json', '--context', d / 'missing.json')
            self.assertEqual(out['decision'], 'defer'); self.assertIn('context unreadable: FileNotFoundError', out['why'])
            code, out = run(d / 'bad', '--mission', d / 'mission.json', '--context', d / 'ctx.json')
            self.assertEqual((code, out['decision']), (1, 'invalid_registry'))
            with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
                jarvis.main(['--home', str(d / 'h'), 'route', str(d / 'reg.json'), '--mission', str(d / 'mission.json'), '--context', str(d / 'ctx.json'),
                             '--event-mission', 'mission-OTHER'])


if __name__ == '__main__': unittest.main()
