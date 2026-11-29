#!/usr/bin/env python3
"""v1.0 offline end-to-end harness.

Runs one synthetic mission through Discovery -> Context -> Readiness -> Planning -> Routing -> Delegation -> Checkpoint ->
Recovery -> Validation -> Evidence -> Learning -> Recommendation using only local modules and a temp directory. The executor is
a deterministic stand-in, so the result is OFFLINE_VALIDATED at most: it proves the integration, not live provider behavior.
"""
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
from validate import ROOT, validate

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)
SNAPSHOT = {'tasks': [{'id': 'SYN-1', 'state': 'todo', 'priority': 1, 'files': ['out.txt']},
                      {'id': 'SYN-2', 'state': 'todo', 'depends_on': ['SYN-1'], 'files': ['other.txt']}],
            'ci': [{'name': 'unit', 'status': 'pass', 'at': 1}], 'release': {'required': ['SYN-1']}}


def _execution(task, head):
    ev = [{'kind': 'test', 'ref': 'test/1', 'status': 'observed'}, {'kind': 'delegation', 'ref': 'stand-in-executor', 'status': 'simulated'}]
    return {'contract_version': '1.0', 'task': {'id': task, 'objective': 'write deterministic file', 'source_ref': 'e2e'},
            'executor': {'provider': 'copilot', 'model': 'claude-haiku-5.5', 'reasoning': 'low', 'agent_id': 'stand-in'},
            'ownership': {'coordinator_id': 'coordinator', 'executor_id': 'stand-in', 'reviewer_id': None},
            'review': {'required': False, 'status': 'not_applicable', 'evidence_ref': None}, 'quality_profile': 'contract_only',
            'worktree': {'path': 'tmp', 'branch': 'e2e', 'head': head}, 'artifacts': [{'kind': 'file', 'ref': 'out.txt'}], 'evidence': ev,
            'tests': [{'id': 'contract', 'required': True, 'status': 'passed', 'evidence_ref': 'test/1'}],
            'acceptance': [{'id': 'file-written', 'required': True, 'status': 'passed', 'evidence_ref': 'test/1'}],
            'blockers': [], 'state': 'complete', 'next_step': 'coordinator records completion'}


def run(workdir=None):
    """Returns {'ok', 'stages': [{'stage','ok','detail'}], 'status': 'OFFLINE_VALIDATED'}. Deterministic."""
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(workdir or tmp); w.mkdir(parents=True, exist_ok=True)
        home, work = w / 'home', w / 'work'; home.mkdir(exist_ok=True); work.mkdir(exist_ok=True)
        mission, result = 'e2e-1', []
        jarvis.emit(home, 'mission.created', mission, now='2026-11-29T19:20:00Z')

        def stage(name, ok, detail=None):
            result.append({'stage': name, 'ok': bool(ok), 'detail': detail})
            if ok: jarvis.emit(home, 'stage.completed', mission, {'stage': name}, now='2026-11-29T19:20:00Z')
            return ok

        nxt = proactive.next_missions(SNAPSHOT)
        if not stage('discovery', nxt and nxt[0]['id'] == 'SYN-1', nxt): return _done(result, home, mission)
        store = [{'id': 'f1', 'kind': 'fact', 'text': 'write deterministic file out.txt', 'status': 'active', 'created_at': '2026-11-01T00:00:00Z', 'evidence_ref': 'e'}]
        ctx = economy.context_plan('low'); hits = knowledge.retrieve(store, 'write deterministic file')
        if not stage('context', hits and 'bootstrap' in ctx, hits): return _done(result, home, mission)
        recs = json.loads((ROOT / 'examples/providers-2026-11-29.json').read_text())
        bud = efficiency.plan_budget('low', 100 - recs[0]['quota']['used_percent'])
        if not stage('readiness', bud['admit'], bud): return _done(result, home, mission)
        par = efficiency.parallelism_advice([{'id': t['id'], 'depends_on': t.get('depends_on', []), 'files': t['files']} for t in SNAPSHOT['tasks']])
        if not stage('planning', par['batches'] == [['SYN-1'], ['SYN-2']], par): return _done(result, home, mission)
        route = providers.select(recs, 'low', now=NOW, operator_authorized=True)
        jarvis.emit(home, 'routing.decided', mission, {'decision': route['decision'], 'mode': route['mode'], 'candidate': route['candidate']}, now='2026-11-29T19:20:00Z')
        if not stage('routing', route['decision'] == 'admit' and route['mode'] == 'conservation', route): return _done(result, home, mission)
        (work / 'out.txt').write_text('synthetic\n')
        jarvis.emit(home, 'agent.state', mission, {'agent_id': 'stand-in', 'state': 'complete'}, now='2026-11-29T19:20:00Z')
        stage('delegation', True, 'deterministic stand-in executor (simulated)')
        chain = home / 'chain.jsonl'
        resilience.append_checkpoint(chain, 'SYN-1', work, ['out.txt'], 'after write', git_head='abcdef012345', now=NOW)
        jarvis.emit(home, 'checkpoint.recorded', mission, {'seq': 1}, now='2026-11-29T19:20:00Z')
        stage('checkpoint', resilience.verify_chain(resilience.load_chain(chain), work) == [])
        (work / 'out.txt').write_text('tampered\n')
        broken = resilience.verify_chain(resilience.load_chain(chain), work)
        (work / 'out.txt').write_text('synthetic\n')
        healed = resilience.verify_chain(resilience.load_chain(chain), work)
        if not stage('recovery', broken and not healed, {'detected': broken}): return _done(result, home, mission)
        rec = _execution('SYN-1', 'abcdef012345')
        errs = validate('execution', rec)
        if not stage('validation', not errs, errs): return _done(result, home, mission)
        ledger = home / 'ledger.jsonl'
        efficiency.ledger_append(ledger, {'task_id': 'SYN-1', 'agent_id': 'stand-in', 'provider': 'copilot', 'model': 'claude-haiku-5.5', 'reasoning': 'low',
                                          'tokens_input': None, 'tokens_output': None, 'context_tokens': None, 'elapsed_seconds': None,
                                          'outcome': 'accepted', 'rework_cycles': 0, 'human_interventions': 0, 'origin': 'unknown'})
        agg = efficiency.aggregate(efficiency.ledger_load(ledger), 'task_id')
        if not stage('evidence', agg['SYN-1']['accepted'] == 1 and agg['SYN-1']['tokens_per_accepted_measured'] is None, agg): return _done(result, home, mission)
        kstore = home / 'knowledge.jsonl'
        knowledge.append(kstore, knowledge.feedback_record({'status': 'passed', 'summary': 'e2e synthetic write validated', 'evidence_ref': 'test/1'}, 'f-e2e', '2026-11-29T19:20:00Z'))
        if not stage('learning', len(knowledge.load(kstore)) == 1): return _done(result, home, mission)
        rep = proactive.health_report(SNAPSHOT)
        recs_out = knowledge.recommendations([])
        if not stage('recommendation', rep['read_only'] and recs_out == [] and rep['release']['ready'] is False, rep['release']): return _done(result, home, mission)
        jarvis.emit(home, 'mission.completed', mission, now='2026-11-29T19:20:00Z')
        return _done(result, home, mission)


def _done(result, home, mission):
    ok = len(result) == len(jarvis.STAGES) and all(r['ok'] for r in result)
    state = jarvis.mission_state(home, mission)
    return {'ok': ok, 'status': 'OFFLINE_VALIDATED' if ok else 'FAILED', 'stages': result, 'mission_status': state['status'],
            'limits': 'stand-in executor; no live provider, no real project, not LIVE_REAL'}


if __name__ == '__main__':
    out = run(); print(json.dumps(out, indent=2)); sys.exit(0 if out['ok'] else 1)
