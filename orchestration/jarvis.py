#!/usr/bin/env python3
"""v0.9 Integration & Observability: unified `jarvis` CLI, structured events, mission state, diagnostics, install/upgrade/rollback.

Python stdlib and local files only. No daemon, no orchestrator, no network. State lives under --home (or $JARVIS_PLATFORM_HOME).
Install targets are always explicit; nothing is activated globally.
"""
import argparse
import fcntl
import functools
import subprocess
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import efficiency
import knowledge
import proactive
import providers
import recovery_policy
import jarvis_intel
from intel import adapters, pipeline
from validate import ROOT

EVENT_VERSION = '1.0'
SUPPORTED_CONTRACTS = {'1.0'}
EVENT_TYPES = ('mission.created', 'stage.completed', 'routing.decided', 'checkpoint.recorded', 'agent.state', 'mission.completed', 'mission.blocked')
STAGES = ('discovery', 'context', 'readiness', 'planning', 'routing', 'delegation', 'checkpoint', 'recovery', 'validation', 'evidence', 'learning', 'recommendation')
PAYLOAD = ('contracts', 'intel', 'validate.py', 'providers.py', 'economy.py', 'resilience.py', 'continuity_journal.py', 'continuity_authority.py', 'discovery_gate.py', 'resource_policy.py', 'quality_gate.py', 'operations_intel.py', 'factory_plan.py', 'delegation_policy.py', 'evidence_handoff.py', 'paired_evaluation.py', 'strategy_experiments.py', 'skill_selection.py', 'role_router.py', 'traycer_adapter.py', 'traycer_shadow.py', 'traycer_cli_reader.py', 'hook_observations.py', 'hook_metadata.py', 'manual_pilot.py', 'pilot_scope.py', 'offline_demo.py', 'budget_capacity.py', 'recovery_policy.py', 'efficiency.py', 'knowledge.py', 'proactive.py', 'jarvis_intel.py', 'e2e.py', 'examples', 'jarvis.py')


def _now(): return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def home_dir(arg=None):
    h = arg or os.environ.get('JARVIS_PLATFORM_HOME')
    if not h: raise SystemExit('state home required: pass --home or set JARVIS_PLATFORM_HOME')
    p = Path(h); p.mkdir(parents=True, exist_ok=True); return p


# ---- events -----------------------------------------------------------------------------------------------------------
def emit(home, etype, mission_id, data=None, now=None):
    if etype not in EVENT_TYPES: raise ValueError(f'unknown event type {etype}')
    if etype == 'stage.completed' and (data or {}).get('stage') not in STAGES: raise ValueError('unknown stage')
    need = {'agent.state': ('agent_id', 'state')}.get(etype, ())
    if missing := [k for k in need if k not in (data or {})]: raise ValueError(f'{etype} requires {missing}')
    path = Path(home) / 'events.jsonl'
    with (Path(home) / 'events.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # seq read + append must be atomic across processes; ponytail: POSIX only
        seq = len(path.read_text().splitlines()) + 1 if path.exists() else 1
        ev = {'v': EVENT_VERSION, 'seq': seq, 'at': now or _now(), 'type': etype, 'mission': mission_id, 'data': data or {}}
        with path.open('a') as f: f.write(json.dumps(ev, sort_keys=True) + '\n'); f.flush(); os.fsync(f.fileno())
    return ev


def events(home, mission=None):
    path = Path(home) / 'events.jsonl'
    evs = []
    if path.exists():
        with (Path(home) / 'events.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH); lines = path.read_text().splitlines()
        evs = [json.loads(l) for l in lines if l.strip()]
    return [e for e in evs if mission is None or e['mission'] == mission]


def mission_state(home, mission):
    evs, st = events(home, mission), {'mission': mission, 'status': 'unknown', 'stages': [], 'routing': [], 'checkpoints': 0, 'agents': {}, 'blocked_reason': None}
    for e in evs:
        t, d = e['type'], e['data']
        if t == 'mission.created': st['status'] = 'running'
        elif t == 'stage.completed': st['stages'].append(d['stage'])
        elif t == 'routing.decided': st['routing'].append(d)
        elif t == 'checkpoint.recorded': st['checkpoints'] += 1
        elif t == 'agent.state': st['agents'][d['agent_id']] = d['state']
        elif t == 'mission.blocked': st['status'], st['blocked_reason'] = 'blocked', d.get('reason')
        elif t == 'mission.completed': st['status'] = 'complete'
    st['next_stage'] = next((s for s in STAGES if s not in st['stages']), None)
    return st


def routing_history(home):
    return [{'mission': e['mission'], 'at': e['at'], **e['data']} for e in events(home) if e['type'] == 'routing.decided']


# ---- diagnostics ------------------------------------------------------------------------------------------------------
def contract_versions(root=ROOT):
    out = {}
    for p in sorted((Path(root) / 'contracts').glob('*.json')):
        d = json.loads(p.read_text())
        v = d.get('version') or (d.get('properties', {}).get('contract_version', {}) or {}).get('const')
        out[p.name] = v
    return out


def compat(root=ROOT):
    vs = contract_versions(root)
    # The role router consumes the new profile-based policy only. Do not
    # globally allow new versions of unrelated contracts.
    specific = {'role-routing-policy.json': {'1.1'}}
    unsupported = sorted(k for k, v in vs.items()
                         if v is not None and v not in specific.get(k, SUPPORTED_CONTRACTS))
    return {'ok': not unsupported, 'supported': sorted(SUPPORTED_CONTRACTS),
            'supported_by_contract': {k: sorted(v) for k, v in specific.items()},
            'unsupported': unsupported,
            'unversioned': sorted(k for k, v in vs.items() if v is None)}


def doctor(home=None, root=ROOT):
    checks = [{'name': 'python>=3.9', 'ok': sys.version_info >= (3, 9), 'detail': sys.version.split()[0]}]
    try: vs = contract_versions(root); checks.append({'name': 'contracts parse', 'ok': True, 'detail': f'{len(vs)} files'})
    except (OSError, ValueError) as e: checks.append({'name': 'contracts parse', 'ok': False, 'detail': str(e)})
    c = compat(root) if checks[-1]['ok'] else {'ok': False}
    checks.append({'name': 'contract compatibility', 'ok': c['ok'], 'detail': c.get('unsupported', [])})
    checks.append({'name': 'model registry', 'ok': not efficiency.registry_errors(), 'detail': efficiency.registry_errors()})
    for m in PAYLOAD:
        if not (Path(root) / m).exists(): checks.append({'name': f'payload {m}', 'ok': False, 'detail': 'missing'})
    if home:
        try:
            with tempfile.NamedTemporaryFile(dir=home): pass
            checks.append({'name': 'state home writable', 'ok': True, 'detail': str(home)})
        except OSError as e: checks.append({'name': 'state home writable', 'ok': False, 'detail': str(e)})
    return {'ok': all(c['ok'] for c in checks), 'checks': checks}


# ---- install / upgrade / rollback --------------------------------------------------------------------------------------
def _hash_tree(d):
    d, h = Path(d), hashlib.sha256()
    files = [p for p in d.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.relative_to(d) != Path('MANIFEST.json')]
    for p in sorted(files, key=lambda p: str(p.relative_to(d))): h.update(str(p.relative_to(d)).encode()); h.update(p.read_bytes())
    return h.hexdigest()


def _hash_payload(root):
    root, h = Path(root), hashlib.sha256()
    files = []
    for item in PAYLOAD:
        path = root / item
        files.extend([path] if path.is_file() else (p for p in path.rglob('*') if p.is_file() and '__pycache__' not in p.parts) if path.is_dir() else [])
    for p in sorted(files, key=lambda p: str(p.relative_to(root))):
        h.update(str(p.relative_to(root)).encode()); h.update(p.read_bytes())
    return h.hexdigest()


def _locked(fn):
    @functools.wraps(fn)
    def w(target, *a, **k):
        Path(target).mkdir(parents=True, exist_ok=True)
        with (Path(target) / '.install.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX); return fn(target, *a, **k)  # keeps current/previous consistent across concurrent upgrades
    return w


@_locked
def install(target, version, src=ROOT):
    """Copy the payload to target/versions/<version>, verify its hash, then repoint `current`. The old version stays as `previous`."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', version): raise ValueError('invalid version string')
    target, dest = Path(target), Path(target) / 'versions' / version
    state = _read_state(target)
    if dest.exists():
        if version in (state.get('current'), state.get('previous')): raise ValueError(f'version {version} already installed')
        shutil.rmtree(dest)  # unreferenced leftover from a crashed install or a rolled-back version
    stage = Path(target) / f'.stage-{version}'
    if stage.exists(): shutil.rmtree(stage)
    stage.mkdir(parents=True)
    source_digest = _hash_payload(src)
    for m in PAYLOAD:
        s = Path(src) / m
        if s.is_dir(): shutil.copytree(s, stage / m, ignore=shutil.ignore_patterns('__pycache__'))
        elif s.exists(): shutil.copy2(s, stage / m)
        else: shutil.rmtree(stage); raise FileNotFoundError(f'payload missing: {m}')
    digest = _hash_tree(stage)
    if digest != source_digest or _hash_payload(src) != source_digest:
        shutil.rmtree(stage)
        raise ValueError('source and staged payload integrity mismatch')
    (stage / 'MANIFEST.json').write_text(json.dumps({'version': version, 'sha256': digest, 'installed_at': _now()}, indent=2))
    (Path(target) / 'versions').mkdir(exist_ok=True)
    stage.rename(dest)
    state = {'current': version, 'previous': state.get('current')}
    _write_state(target, state)
    return {'installed': version, 'sha256': digest, 'previous': state['previous']}


def _read_state(target):
    p = Path(target) / 'state.json'
    return json.loads(p.read_text()) if p.exists() else {}


def _write_state(target, state):
    tmp = Path(target) / 'state.json.tmp'
    tmp.write_text(json.dumps(state, indent=2)); tmp.replace(Path(target) / 'state.json')


def verify_install(target):
    state = _read_state(target)
    if not state.get('current'): return {'ok': False, 'why': 'nothing installed'}
    d = Path(target) / 'versions' / state['current']
    man = json.loads((d / 'MANIFEST.json').read_text())
    return {'ok': _hash_tree(d) == man['sha256'], 'version': state['current']}


@_locked
def rollback(target):
    state = _read_state(target)
    prev = state.get('previous')
    if not prev or not (Path(target) / 'versions' / prev).exists(): raise ValueError('no previous version to roll back to')
    man = json.loads((Path(target) / 'versions' / prev / 'MANIFEST.json').read_text())
    if _hash_tree(Path(target) / 'versions' / prev) != man['sha256']: raise ValueError('previous version failed integrity check')
    _write_state(target, {'current': prev, 'previous': None, 'rolled_back_from': state['current']})
    return {'current': prev, 'rolled_back_from': state['current']}


# ---- smoke ------------------------------------------------------------------------------------------------------------
def smoke():
    with tempfile.TemporaryDirectory() as d:
        home = Path(d) / 'home'; home.mkdir()
        steps = []
        def step(name, fn):
            try: ok = bool(fn())
            except Exception as e: ok = False; name += f' ({type(e).__name__}: {e})'
            steps.append({'name': name, 'ok': ok})
        step('doctor', lambda: doctor(home)['ok'])
        step('event+state', lambda: (emit(home, 'mission.created', 'm') and mission_state(home, 'm')['status'] == 'running'))
        step('efficiency budget', lambda: efficiency.plan_budget('low', 50)['admit'])
        step('knowledge retrieval', lambda: knowledge.retrieve([{'id': 'a', 'kind': 'fact', 'text': 'quota reserve', 'status': 'active'}], 'quota') != [])
        step('intel+health on fixtures', lambda: proactive.health_report(pipeline.analyze(*_fixture_inputs()))['read_only'])
        step('e2e harness', lambda: __import__('e2e').run()['ok'])
        step('v2 offline integrated demo', lambda: __import__('offline_demo').run()['ok'])
        step('install/upgrade/rollback', lambda: _smoke_install(Path(d) / 'target'))
        return {'ok': all(s['ok'] for s in steps), 'steps': steps}


def _fixture_inputs():
    import e2e
    snap, ctx, recs = e2e.fixtures()
    return snap, ctx, recs


def _installed_e2e(target):
    """Run the harness from the installed payload (not the source tree) and require it to import from there."""
    d = Path(target) / 'versions' / _read_state(target)['current']
    code = f"import sys;sys.path.insert(0,{str(d)!r});import e2e;sys.exit(0 if e2e.run()['ok'] and e2e.__file__.startswith({str(d)!r}) else 1)"
    return subprocess.run([sys.executable, '-c', code], cwd=d, capture_output=True, env={'PATH': os.environ.get('PATH', '')}).returncode == 0


def _installed_v2_demo(target):
    d = Path(target) / 'versions' / _read_state(target)['current']
    script = d / 'offline_demo.py'
    run = subprocess.run([sys.executable, str(script)], cwd=d, capture_output=True, text=True,
                         timeout=90, env={'PATH': os.environ.get('PATH', '')})
    if run.returncode != 0: return False
    result = json.loads(run.stdout)
    return result.get('ok') is True and result.get('native_status') == 'NOT_RUN'


def _smoke_install(target):
    install(target, '0.0.1'); ok = _installed_e2e(target) and _installed_v2_demo(target)
    install(target, '0.0.2'); ok = ok and verify_install(target)['ok'] and _installed_e2e(target) and _installed_v2_demo(target)
    return ok and rollback(target)['current'] == '0.0.1' and verify_install(target)['ok'] and _installed_e2e(target) and _installed_v2_demo(target)


def route(recs, complexity=None, mission=None, context=None):
    """Admission gate: every record must pass the provider contract before selection; any invalid record blocks. Selection is
    `providers.admission` against the canonical mission and operator context; the tier comes from the mission's complexity, so
    `complexity` is accepted only for call compatibility and ignored."""
    if not isinstance(recs, list) or not recs: return {'decision': 'invalid_registry', 'mode': None, 'candidate': None, 'errors': ['registry must be a non-empty list']}
    errors = [f'{r.get("provider", i) if isinstance(r, dict) else i}: {e}' for i, r in enumerate(recs) for e in (providers.check_record(r) if isinstance(r, dict) else ['record is not an object'])]
    if errors: return {'decision': 'invalid_registry', 'mode': None, 'candidate': None, 'errors': errors}
    return providers.admission(recs, mission, context)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['intel']:  # single v0.5 entry point, not reimplemented here
        sys.argv = ['jarvis_intel', *argv[1:]]; jarvis_intel.main(); return 0
    p = argparse.ArgumentParser(prog='jarvis', description=__doc__)
    p.add_argument('--home')
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('offline-demo', help='Run integrated v2 synthetic validation; no native dispatch')
    q = sub.add_parser('evaluate-pairs', help='Descriptive frozen-design evaluation; no policy promotion'); q.add_argument('design'); q.add_argument('measurements')
    q = sub.add_parser('strategy-experiment', help='Freeze or adjudicate a bounded H2/B2 experiment; no dispatch'); q.add_argument('design'); q.add_argument('--observations'); q.add_argument('--evidence-root')
    q = sub.add_parser('select-skills', help='Bounded version-pinned skill index; no context injection'); q.add_argument('task'); q.add_argument('registry'); q.add_argument('experiments'); q.add_argument('evidence_root')
    q = sub.add_parser('route-role', help='Read-only role/harness/model candidate selection'); q.add_argument('request'); q.add_argument('registry'); q.add_argument('catalog'); q.add_argument('journal_dir')
    q = sub.add_parser('normalize-traycer', help='Normalize captured observations in shadow mode; no live registry writes'); q.add_argument('capture'); q.add_argument('model_map'); q.add_argument('evidence_root')
    q = sub.add_parser('inspect-traycer', help='Inspect reported native capture fields without admission'); q.add_argument('capture')
    q = sub.add_parser('shadow-route', help='Call role router with unprivileged imports'); q.add_argument('request'); q.add_argument('capture'); q.add_argument('model_map'); q.add_argument('evidence_root'); q.add_argument('journal_dir')
    q = sub.add_parser('collect-traycer', help='One-shot allowlisted CLI shadow read; no dispatch'); q.add_argument('binary'); q.add_argument('harness')
    q = sub.add_parser('manual-pilot', help='Record or inspect external operator receipts; no execution authorization'); q.add_argument('design'); q.add_argument('journal_dir'); q.add_argument('evidence_root'); q.add_argument('stage', choices=('status','freeze','executor_start','executor_result','reviewer_start','reviewer_result','close')); q.add_argument('--receipt')
    q = sub.add_parser('pilot-scope', help='Compare pinned Git trees for exact allowed additions; no checkout or authorization'); q.add_argument('binary'); q.add_argument('repository'); q.add_argument('base_revision'); q.add_argument('candidate_revision'); q.add_argument('expected_additions', nargs='+')
    q = sub.add_parser('pilot-scope-policy', help='Verify exact allowed additions/modifications against pinned Git trees'); q.add_argument('binary'); q.add_argument('repository'); q.add_argument('base_revision'); q.add_argument('candidate_revision'); q.add_argument('policy')
    sub.add_parser('doctor'); sub.add_parser('compat'); sub.add_parser('smoke'); sub.add_parser('routing-history')
    e = sub.add_parser('emit'); e.add_argument('type'); e.add_argument('mission'); e.add_argument('--data', default='{}')
    m = sub.add_parser('mission'); m.add_argument('mission')
    h = sub.add_parser('health'); h.add_argument('analysis', help='JSON from `jarvis intel analyze`')
    f = sub.add_parser('assess-recovery', help='Classify a declared failure; never authorizes execution'); f.add_argument('observation')
    sub.add_parser('intel', help='v0.5 engineering intelligence (snapshot/analyze); remaining args go to jarvis_intel.py')
    r = sub.add_parser('route'); r.add_argument('registry'); r.add_argument('--mission', help='canonical mission JSON'); r.add_argument('--context', help='operator admission context JSON'); r.add_argument('--event-mission', help='mission ID for event recording')
    for n in ('install', 'upgrade'):
        i = sub.add_parser(n); i.add_argument('target'); i.add_argument('version')
    rb = sub.add_parser('rollback'); rb.add_argument('target')
    v = sub.add_parser('verify'); v.add_argument('target')
    a = p.parse_args(argv)
    if a.cmd == 'offline-demo': out = __import__('offline_demo').run()
    elif a.cmd == 'evaluate-pairs':
        try:
            out = __import__('paired_evaluation').compare(json.loads(Path(a.design).read_text()), json.loads(Path(a.measurements).read_text()))
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            print(json.dumps({'ok': False, 'error': str(exc)})); return 1
    elif a.cmd == 'strategy-experiment':
        try:
            mod = __import__('strategy_experiments'); design = json.loads(Path(a.design).read_text())
            if bool(a.observations) != bool(a.evidence_root): raise ValueError('observations and evidence-root must be supplied together')
            out = mod.adjudicate(design, json.loads(Path(a.observations).read_text()), a.evidence_root) if a.observations else mod.freeze(design)
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            print(json.dumps({'ok': False, 'error': str(exc), 'authorizes_execution': False})); return 1
    elif a.cmd == 'select-skills':
        try:
            out = __import__('skill_selection').select(*(json.loads(Path(p).read_text()) for p in (a.task, a.registry, a.experiments)), a.evidence_root)
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            print(json.dumps({'ok': False, 'error': str(exc), 'authorizes_execution': False})); return 1
        if out['status'] == 'BLOCKED': print(json.dumps(out, indent=2)); return 1
    elif a.cmd == 'route-role':
        try:
            from continuity_journal import ContinuityJournal
            out = __import__('role_router').recommend(*(json.loads(Path(p).read_text()) for p in (a.request, a.registry, a.catalog)), ContinuityJournal(a.journal_dir))
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            out = {'decision': 'defer', 'reason': 'unreadable_role_routing_input', 'candidate': None, 'authorizes_execution': False}
        if out['decision'] == 'defer': print(json.dumps(out, indent=2)); return 1
    elif a.cmd == 'normalize-traycer':
        try:
            out = __import__('traycer_adapter').normalize(json.loads(Path(a.capture).read_text()), json.loads(Path(a.model_map).read_text()), a.evidence_root)
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            out = {'status': 'BLOCKED', 'authorizes_execution': False, 'reason': 'unreadable_capture'}
        if out['status'] == 'BLOCKED': print(json.dumps(out, indent=2)); return 1
    elif a.cmd in ('inspect-traycer', 'shadow-route'):
        try:
            import traycer_shadow
            from continuity_journal import ContinuityJournal
            capture = json.loads(Path(a.capture).read_text())
            if a.cmd == 'inspect-traycer': out = traycer_shadow.inspect_package(capture) if isinstance(capture, dict) and 'package' in capture else traycer_shadow.inspect_capture(capture)
            else: out = traycer_shadow.shadow_route(json.loads(Path(a.request).read_text()), capture, json.loads(Path(a.model_map).read_text()), a.evidence_root, ContinuityJournal(a.journal_dir))
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            out = {'status': 'BLOCKED', 'authorizes_execution': False, 'reason': 'unreadable_shadow_input'}
        if out['status'] == 'BLOCKED': print(json.dumps(out, indent=2)); return 1
    elif a.cmd == 'collect-traycer':
        out = __import__('traycer_cli_reader').collect(a.binary, a.harness)
        if out['status'] == 'BLOCKED': print(json.dumps(out, indent=2)); return 1
    elif a.cmd == 'manual-pilot':
        try:
            from continuity_journal import ContinuityJournal
            import manual_pilot
            design=json.loads(Path(a.design).read_text())
            journal=ContinuityJournal(a.journal_dir)
            if a.stage=='status' and not a.receipt:
                out=manual_pilot.status(journal,design,a.evidence_root)
            elif a.stage!='status' and a.receipt:
                out=manual_pilot.record(journal,a.evidence_root,design,a.stage,json.loads(Path(a.receipt).read_text()))
            else:
                raise ValueError('receipt required for recording only')
        except (ValueError,OSError,TypeError,KeyError,AttributeError):
            out={'status':'BLOCKED','reason':'invalid_manual_pilot_input','authorizes_execution':False}
        if out['status']=='BLOCKED': print(json.dumps(out,indent=2)); return 1
    elif a.cmd == 'pilot-scope':
        out=__import__('pilot_scope').inspect(a.binary,a.repository,a.base_revision,a.candidate_revision,a.expected_additions)
        if out['status']=='BLOCKED': print(json.dumps(out,indent=2)); return 1
    elif a.cmd == 'pilot-scope-policy':
        try:
            out=__import__('pilot_scope').inspect(a.binary,a.repository,a.base_revision,a.candidate_revision,policy=json.loads(Path(a.policy).read_text()))
        except (ValueError,OSError,TypeError,KeyError,AttributeError):
            out={'status':'BLOCKED','reasons':['invalid_scope_policy'],'authorizes_execution':False}
        if out['status']=='BLOCKED': print(json.dumps(out,indent=2)); return 1
    elif a.cmd == 'doctor': out = doctor(Path(a.home) if a.home else None)
    elif a.cmd == 'compat': out = compat()
    elif a.cmd == 'smoke': out = smoke()
    elif a.cmd == 'emit': out = emit(home_dir(a.home), a.type, a.mission, json.loads(a.data))
    elif a.cmd == 'mission': out = mission_state(home_dir(a.home), a.mission)
    elif a.cmd == 'routing-history': out = routing_history(home_dir(a.home))
    elif a.cmd == 'health': out = proactive.health_report(adapters.load_json(a.analysis))
    elif a.cmd == 'assess-recovery':
        try: observation = json.loads(Path(a.observation).read_text())
        except (OSError, ValueError):
            print(json.dumps(recovery_policy.assess(None), indent=2)); return 1
        out = recovery_policy.assess(observation)
    elif a.cmd == 'route':
        def load(path, label):
            if not path: return None, None
            try: return json.loads(Path(path).read_text()), None
            except (OSError, ValueError) as e: return None, f'{label} unreadable: {type(e).__name__}'
        mission, m_err = load(a.mission, 'mission'); context, c_err = load(a.context, 'context')
        registry, r_err = load(a.registry, 'registry')
        out = route(registry, mission=mission, context=context) if not r_err else {'decision': 'invalid_registry', 'mode': None, 'candidate': None, 'errors': [r_err]}
        if out['decision'] == 'invalid_registry': print(json.dumps(out, indent=2)); return 1
        if m_err or c_err: out = {**out, 'decision': 'defer', 'candidate': None, 'route': None, 'why': '; '.join(x for x in (m_err, c_err) if x)}
        if a.event_mission:
            if not isinstance(mission, dict) or a.event_mission != mission.get('mission_id'): raise SystemExit('event mission must match canonical mission')
            emit(home_dir(a.home), 'routing.decided', a.event_mission, {'decision': out['decision'], 'mode': out['mode'], 'candidate': out['candidate'], 'why': out.get('why')})
    elif a.cmd in ('install', 'upgrade'): out = install(a.target, a.version)
    elif a.cmd == 'rollback': out = rollback(a.target)
    else: out = verify_install(a.target)
    print(json.dumps(out, indent=2))
    return 0 if not isinstance(out, dict) or out.get('ok', True) is not False else 1  # routing-history returns a list


if __name__ == '__main__': sys.exit(main())
