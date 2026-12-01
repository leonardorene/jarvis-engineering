#!/usr/bin/env python3
"""v1.0 offline end-to-end harness over the real v0.5 contracts.

One mission is driven Discovery -> Context -> Readiness -> Planning -> Routing -> Delegation -> Checkpoint -> Recovery ->
Validation -> Evidence -> Learning -> Recommendation. Discovery, readiness, planning (mission contract) and quality gates come
from `intel` (v0.5) on its sanitized fixtures; routing, budget, checkpoints, ledger, knowledge and health come from the other
modules. The executor is a deterministic stand-in, so results are OFFLINE_VALIDATED at most, never LIVE_REAL.
"""
import copy
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import economy
import efficiency
import jarvis
import knowledge
import proactive
import providers
import resilience
from intel import adapters, contracts, pipeline
from validate import ROOT, validate, validate_execution_for_mission

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)
TS = '2026-11-29T19:20:00Z'
FIX = ROOT / 'intel' / 'fixtures'


def fixtures():
    prs = [contracts.normalize_pr(p, 'o/r') for p in adapters.load_json(FIX / 'prs.json')]
    snap = contracts.build_snapshot(adapters.load_linear_export(FIX / 'backlog.json'), prs, adapters.load_json(FIX / 'executions.json'))
    return snap, adapters.load_json(FIX / 'context.json'), adapters.load_json(ROOT / 'examples/providers-fixture.json')


def execution_for(mission, head, ok=True):
    """Execution handoff satisfying the mission's own gates; ok=False omits the last required gate (negative scenario)."""
    required = set(mission['quality_gates']['gates']) | set(mission['quality_gates']['spec_required_gates'])
    gates = [g for g in sorted(required) if g != 'independent_review']
    review = 'independent_review' in required
    if not ok: gates = gates[:-1]
    ev = [{'kind': 'test', 'ref': 'test/1', 'status': 'observed'}, {'kind': 'delegation', 'ref': 'stand-in-executor', 'status': 'simulated'}]
    if review: ev.append({'kind': 'review', 'ref': 'review/1', 'status': 'observed'})
    return {'contract_version': '1.0', 'task': {'id': mission['mission_id'], 'objective': mission['objective'], 'source_ref': mission['source_refs'][0]['ref']},
            'executor': {'provider': 'copilot', 'model': 'claude-haiku-5.5', 'reasoning': 'low', 'agent_id': 'stand-in'},
            'ownership': {'coordinator_id': 'coordinator', 'executor_id': 'stand-in', 'reviewer_id': 'reviewer-stand-in' if review else None},
            'review': {'required': review, 'status': 'passed' if review else 'not_applicable', 'evidence_ref': 'review/1' if review else None},
            'quality_profile': mission['quality_gates']['profiles'][0],
            'required_gates': sorted(required),
            'worktree': {'path': 'tmp', 'branch': 'e2e', 'head': head}, 'artifacts': [{'kind': 'file', 'ref': 'out.txt'}, {'kind': 'checkpoint', 'ref': 'checkpoint/1'}], 'evidence': ev,
            'tests': [{'id': g, 'required': True, 'status': 'passed', 'evidence_ref': 'test/1'} for g in gates],
            'acceptance': [{'id': c['id'], 'required': True, 'status': 'passed', 'evidence_ref': 'test/1', 'reason': None, 'review_ref': 'review/1' if review else None, 'recorded_at': TS, 'authorization_ref': None} for c in mission['continuity']['criteria']] if 'continuity' in mission else [{'id': f'ac{i}', 'required': True, 'status': 'passed', 'evidence_ref': 'test/1'} for i, _ in enumerate(mission['acceptance_criteria'], 1)],
            **({'continuity': {'plan_version': '1.0', 'mission_digest': providers.mission_digest(mission), 'activities': [{'id': a['id'], 'status': 'passed', 'attempt': 1, 'evidence_ref': 'test/1'} for a in mission['continuity']['activities']], 'local_blockers': [], 'global_blockers': [], 'failures': [], 'suspended': False, 'checkpoint_ref': 'checkpoint/1', 'checkpoint_digest': 'a'*64}} if 'continuity' in mission else {}),
            'blockers': [], 'state': 'complete', 'next_step': 'coordinator records completion'}


def run(workdir=None, tamper_checkpoint=False, drop_gate=False, context=None, registry_mod=None, operator_authorized=True):
    """Returns {'ok','status','stages','failed_at','mission_status','limits'}. Deterministic; stops at the first failing stage."""
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(workdir or tmp); w.mkdir(parents=True, exist_ok=True)
        home, work = w / 'home', w / 'work'; home.mkdir(exist_ok=True); work.mkdir(exist_ok=True)
        snap, ctx, recs = fixtures()
        ctx = ctx if context is None else context
        if registry_mod: recs = registry_mod(copy.deepcopy(recs))
        result = []
        jarvis.emit(home, 'mission.created', 'e2e', now=TS)

        def stage(name, ok, detail=None):
            result.append({'stage': name, 'ok': bool(ok), 'detail': detail})
            if ok: jarvis.emit(home, 'stage.completed', 'e2e', {'stage': name}, now=TS)
            return bool(ok)

        def stop(reason):
            jarvis.emit(home, 'mission.blocked', 'e2e', {'reason': reason}, now=TS)
            return _done(result, home)

        a = pipeline.analyze(snap, ctx, recs, NOW)
        rank = a['prioritization']['ranking']
        if not stage('discovery', rank, [r['id'] for r in rank]): return stop('no ready issue')
        iid = rank[0]['id']; mission = a['missions'][iid]['mission']
        hits = knowledge.retrieve([{'id': 'f1', 'kind': 'fact', 'text': mission['objective'], 'status': 'active', 'created_at': TS, 'evidence_ref': 'e'}], mission['objective'])
        if not stage('context', hits and mission['context_budget']['bootstrap'] == economy.context_plan(mission['complexity']['level'])['bootstrap'], hits): return stop('context')
        rec = {r['id']: r for r in a['readiness']}[iid]
        bud = efficiency.plan_budget(mission['complexity']['level'], 100 - recs[0]['quota']['used_percent'])
        if not stage('readiness', rec['status'] == 'ready' and bud['admit'], {'readiness': rec['status'], 'budget': bud}): return stop('not ready or over budget')
        if not stage('planning', mission and not validate('mission', mission), validate('mission', mission)): return stop('invalid mission')
        route = providers.select(recs, mission['complexity']['level'], now=NOW, operator_authorized=operator_authorized)
        jarvis.emit(home, 'routing.decided', 'e2e', {'decision': route['decision'], 'mode': route['mode'], 'candidate': route['candidate']}, now=TS)
        if not stage('routing', route['decision'] == 'admit', route): return stop(route['why'])
        (work / 'out.txt').write_text('synthetic\n')
        jarvis.emit(home, 'agent.state', 'e2e', {'agent_id': 'stand-in', 'state': 'complete'}, now=TS)
        stage('delegation', True, 'deterministic stand-in executor (simulated)')
        chain = home / 'chain.jsonl'
        checkpoint = resilience.append_checkpoint(chain, mission['mission_id'], work, ['out.txt'], 'after write', git_head='abcdef012345', now=NOW)
        jarvis.emit(home, 'checkpoint.recorded', 'e2e', {'seq': 1}, now=TS)
        stage('checkpoint', not resilience.verify_chain(resilience.load_chain(chain), work))
        if tamper_checkpoint: (work / 'out.txt').write_text('tampered\n')  # simulated corruption in a disposable dir
        broken = resilience.verify_chain(resilience.load_chain(chain), work)
        restored = resilience.restore_checkpoint(resilience.load_chain(chain), work, checkpoint['entry_sha256']) if broken else []
        healed = resilience.verify_chain(resilience.load_chain(chain), work)
        if not stage('recovery', not healed and (not tamper_checkpoint or restored == ['out.txt']), {'detected': broken, 'restored': restored, 'recovered': bool(broken) and not healed}): return stop('recovery failed')
        ex = execution_for(mission, 'abcdef012345', ok=not drop_gate); errs = validate_execution_for_mission(mission, ex)
        if not stage('validation', not errs, errs): return stop('validation failed')
        ledger = home / 'ledger.jsonl'
        efficiency.ledger_append(ledger, {'task_id': iid, 'agent_id': 'stand-in', 'provider': 'copilot', 'model': 'claude-haiku-5.5', 'reasoning': 'low',
                                          'tokens_input': None, 'tokens_output': None, 'context_tokens': None, 'elapsed_seconds': None,
                                          'outcome': 'accepted', 'rework_cycles': 0, 'human_interventions': 0, 'origin': 'unknown'})
        agg = efficiency.aggregate(efficiency.ledger_load(ledger), 'task_id')[iid]
        if not stage('evidence', agg['accepted'] == 1 and agg['tokens_per_accepted_measured'] is None, agg): return stop('evidence')
        kstore = home / 'knowledge.jsonl'
        knowledge.append(kstore, knowledge.feedback_record({'status': 'passed', 'summary': f'{iid} synthetic mission validated offline', 'evidence_ref': 'test/1'}, 'f-e2e', TS))
        if not stage('learning', len(knowledge.load(kstore)) == 1): return stop('learning')
        rep = proactive.health_report(a)
        if not stage('recommendation', rep['read_only'] and rep['next_missions'], rep['next_missions']): return stop('recommendation')
        jarvis.emit(home, 'mission.completed', 'e2e', now=TS)
        return _done(result, home)


def _done(result, home):
    ok = len(result) == len(jarvis.STAGES) and all(r['ok'] for r in result)
    failed = next((r['stage'] for r in result if not r['ok']), None)
    return {'ok': ok, 'status': 'OFFLINE_VALIDATED' if ok else 'FAILED', 'stages': result, 'failed_at': failed,
            'mission_status': jarvis.mission_state(home, 'e2e')['status'], 'limits': 'stand-in executor; sanitized fixtures; not LIVE_REAL'}


if __name__ == '__main__':
    out = run(); print(json.dumps(out, indent=2)); sys.exit(0 if out['ok'] else 1)
