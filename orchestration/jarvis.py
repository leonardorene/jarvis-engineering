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
import re
from datetime import datetime, timezone
from pathlib import Path

import efficiency
import knowledge
import proactive
import providers
import jarvis_intel
from intel import adapters, pipeline
from validate import ROOT

EVENT_VERSION = '1.0'
SUPPORTED_CONTRACTS = {'1.0'}
EVENT_TYPES = ('mission.created', 'stage.completed', 'routing.decided', 'checkpoint.recorded', 'agent.state', 'mission.completed', 'mission.blocked', 'continuity.recorded', 'continuity.claimed')
STAGES = ('discovery', 'context', 'readiness', 'planning', 'routing', 'delegation', 'checkpoint', 'recovery', 'validation', 'evidence', 'learning', 'recommendation')
PAYLOAD = ('contracts', 'intel', 'validate.py', 'providers.py', 'economy.py', 'resilience.py', 'efficiency.py', 'knowledge.py', 'proactive.py', 'jarvis_intel.py', 'e2e.py', 'examples', 'jarvis.py')


def _now(): return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def home_dir(arg=None):
    h = arg or os.environ.get('JARVIS_PLATFORM_HOME')
    if not h: raise SystemExit('state home required: pass --home or set JARVIS_PLATFORM_HOME')
    p = Path(h); p.mkdir(parents=True, exist_ok=True); return p


# ---- events -----------------------------------------------------------------------------------------------------------
def _fsync_dir(path):
    fd = os.open(str(path), os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


def _atomic_write(path, content):
    path = Path(path); fd, tmp = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f: f.write(content); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path); _fsync_dir(path.parent)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def _recovery_marker(home): return Path(home) / 'events.recovery-required.json'


def _quarantine_tail(home, valid_prefix, tail):
    """Durably retain an incomplete final JSONL record before repairing its journal."""
    path = Path(home) / 'events.jsonl'
    digest = hashlib.sha256(tail).hexdigest()
    backup = Path(home) / f'events.jsonl.corrupt-{digest}'
    if backup.exists() and backup.read_bytes() != tail:
        raise ValueError('journal quarantine digest collision; refusing recovery')
    if not backup.exists():
        fd = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as f: f.write(tail); f.flush(); os.fsync(f.fileno())
        _fsync_dir(backup.parent)
    marker = _recovery_marker(home)
    try: state = json.loads(marker.read_text()) if marker.exists() else {'quarantined': [], 'missions': [], 'resolved': [], 'unknown_mission': False}
    except (OSError, ValueError, KeyError, TypeError): raise ValueError('journal recovery marker is corrupt; refusing recovery')
    for line in valid_prefix.splitlines():
        if not line.strip(): continue
        event = json.loads(line)
        if event.get('type') in ('continuity.recorded', 'continuity.claimed'):
            state['missions'] = sorted(set(state.get('missions', [])) | {event['mission']})
    match = re.search(rb'"mission"\s*:\s*"([^"\\]*)"', tail)
    if match:
        state['missions'] = sorted(set(state.get('missions', [])) | {match.group(1).decode('utf-8')})
    else:
        state['unknown_mission'] = True
    refs = state.get('quarantined', [])
    if backup.name not in refs:
        refs.append(backup.name)
        state['quarantined'] = refs
    _atomic_write(marker, json.dumps(state, sort_keys=True).encode() + b'\n')
    _atomic_write(path, valid_prefix)


def _load_events_locked(home):
    path = Path(home) / 'events.jsonl'
    if not path.exists(): return []
    raw = path.read_bytes()
    chunks = raw.splitlines(keepends=True)
    events_out, valid = [], bytearray()
    for index, chunk in enumerate(chunks):
        has_newline = chunk.endswith(b'\n')
        line = chunk[:-1] if has_newline else chunk
        if line.endswith(b'\r'): line = line[:-1]
        if not line.strip():
            valid.extend(chunk); continue
        try:
            event = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            if index == len(chunks) - 1 and not has_newline:
                _quarantine_tail(home, bytes(valid), chunk)
                return _load_events_locked(home)
            raise ValueError(f'journal corruption before final record at line {index + 1}') from exc
        if not isinstance(event, dict) or not {'v', 'seq', 'at', 'type', 'mission', 'data'} <= event.keys():
            raise ValueError(f'journal event shape invalid at line {index + 1}')
        if event['seq'] != len(events_out) + 1:
            raise ValueError(f'journal sequence invalid at line {index + 1}')
        if not isinstance(event['data'], dict) or not isinstance(event['mission'], str):
            raise ValueError(f'journal event payload invalid at line {index + 1}')
        events_out.append(event); valid.extend(chunk)
    if raw and not raw.endswith(b'\n'):
        _atomic_write(path, bytes(valid) + b'\n')
    return events_out


def _acknowledge_recovery(home, mission_id):
    marker = _recovery_marker(home)
    if not marker.exists(): return
    state = json.loads(marker.read_text())
    if state.get('unknown_mission'):
        raise ValueError('quarantined tail has no recoverable mission ID; manual journal review required')
    missions = set(state.get('missions', []))
    if mission_id not in missions:
        raise ValueError('recovery snapshot mission is not in the quarantined journal scope')
    resolved = set(state.get('resolved', [])); resolved.add(mission_id)
    if missions <= resolved:
        marker.unlink(); _fsync_dir(marker.parent)
    else:
        state['resolved'] = sorted(resolved)
        _atomic_write(marker, json.dumps(state, sort_keys=True).encode() + b'\n')


def emit(home, etype, mission_id, data=None, now=None, mission_contract=None):
    if etype not in EVENT_TYPES: raise ValueError(f'unknown event type {etype}')
    if etype == 'stage.completed' and (data or {}).get('stage') not in STAGES: raise ValueError('unknown stage')
    need = {'agent.state': ('agent_id', 'state')}.get(etype, ())
    if missing := [k for k in need if k not in (data or {})]: raise ValueError(f'{etype} requires {missing}')
    path = Path(home) / 'events.jsonl'
    if etype == 'continuity.recorded':
        from validate import validate
        if not isinstance(mission_contract, dict) or mission_contract.get('mission_id') != mission_id:
            raise ValueError('continuity.recorded requires the matching canonical mission contract')
        mission_errors = validate('mission', mission_contract)
        if mission_errors or not mission_contract.get('continuity'):
            raise ValueError('invalid continuity mission: ' + '; '.join(mission_errors or ['mission has no continuity plan']))
    with (Path(home) / 'events.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # seq read + append must be atomic across processes; ponytail: POSIX only
        prior = _load_events_locked(home)
        if etype == 'continuity.recorded':
            from resilience import continuity_snapshot_errors
            claims = [e['data'] for e in prior if e['mission'] == mission_id and e['type'] == 'continuity.claimed']
            snapshot_errors = continuity_snapshot_errors(mission_contract['continuity'], (data or {}).get('snapshot'), mission_contract['scope'], providers.mission_digest(mission_contract), claims)
            if snapshot_errors: raise ValueError('invalid continuity snapshot: ' + '; '.join(snapshot_errors))
        marker = _recovery_marker(home)
        quarantined = []
        recovery_state = {}
        if marker.exists():
            try:
                recovery_state = json.loads(marker.read_text())
                quarantined = recovery_state['quarantined']
            except (OSError, ValueError, KeyError, TypeError): raise ValueError('journal recovery marker is corrupt; refusing to append')
            for ref in quarantined:
                if not isinstance(ref, str) or Path(ref).name != ref:
                    raise ValueError('quarantined journal reference is invalid; refusing recovery acknowledgement')
                backup = Path(home) / ref
                if not backup.is_file() or hashlib.sha256(backup.read_bytes()).hexdigest() != ref.rsplit('-', 1)[-1]:
                    raise ValueError('quarantined journal evidence is missing or changed; refusing recovery acknowledgement')
        if etype == 'continuity.recorded':
            if quarantined and recovery_state.get('unknown_mission'):
                raise ValueError('quarantined tail has no recoverable mission ID; manual journal review required')
            if quarantined and mission_id not in recovery_state.get('missions', []):
                raise ValueError('recovery snapshot mission is not in the quarantined journal scope')
            if quarantined and not set(quarantined) <= set((data or {}).get('snapshot', {}).get('recovery_refs', [])):
                raise ValueError('recovery snapshot must explicitly reference every quarantined journal tail')
        idem = (data or {}).get('idempotency_key')
        if etype == 'continuity.recorded' and not idem: raise ValueError('continuity.recorded requires idempotency_key')
        if idem:
            old = next((e for e in prior if e['mission'] == mission_id and e['type'] == etype and e['data'].get('idempotency_key') == idem), None)
            if old:
                if etype == 'continuity.recorded' and old['data'] != (data or {}): raise ValueError('idempotency key reused with different continuity state')
                # The event append may have reached disk while acknowledgement
                # was interrupted. Reapply the validated acknowledgement on
                # exact replay; _acknowledge_recovery is idempotent per mission.
                if etype == 'continuity.recorded' and quarantined:
                    _acknowledge_recovery(home, mission_id)
                return old
        if etype == 'continuity.recorded':
            from resilience import continuity_snapshot_transition_errors
            previous = next((e['data']['snapshot'] for e in reversed(prior) if e['mission'] == mission_id and e['type'] == etype), None)
            if previous:
                changes = continuity_snapshot_transition_errors(previous, (data or {}).get('snapshot'))
                if changes: raise ValueError('continuity snapshot rollback: ' + '; '.join(changes))
        seq = len(prior) + 1
        ev = {'v': EVENT_VERSION, 'seq': seq, 'at': now or _now(), 'type': etype, 'mission': mission_id, 'data': data or {}}
        with path.open('a') as f: f.write(json.dumps(ev, sort_keys=True) + '\n'); f.flush(); os.fsync(f.fileno())
        if etype == 'continuity.recorded' and quarantined: _acknowledge_recovery(home, mission_id)
    return ev


def events(home, mission=None):
    path = Path(home) / 'events.jsonl'
    evs = []
    with (Path(home) / 'events.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); evs = _load_events_locked(home)
    return [e for e in evs if mission is None or e['mission'] == mission]


def mission_state(home, mission):
    evs, st = events(home, mission), {'mission': mission, 'status': 'unknown', 'stages': [], 'routing': [], 'checkpoints': 0, 'agents': {}, 'blocked_reason': None, 'continuity': {}, 'continuity_claims': [], 'failure_groups': []}
    for e in evs:
        t, d = e['type'], e['data']
        if t == 'mission.created': st['status'] = 'running'
        elif t == 'stage.completed': st['stages'].append(d['stage'])
        elif t == 'routing.decided': st['routing'].append(d)
        elif t == 'checkpoint.recorded': st['checkpoints'] += 1
        elif t == 'agent.state': st['agents'][d['agent_id']] = d['state']
        elif t == 'mission.blocked': st['status'], st['blocked_reason'] = 'blocked', d.get('reason')
        elif t == 'mission.completed': st['status'] = 'complete'
        elif t == 'continuity.recorded':
            st['continuity'] = d.get('snapshot', st['continuity'])
            from resilience import continuity_failures
            st['failure_groups'] = continuity_failures(st['continuity'].get('failures', []))
        elif t == 'continuity.claimed': st['continuity_claims'].append(d)
    st['next_stage'] = next((s for s in STAGES if s not in st['stages']), None)
    return st


def record_continuity(home, mission_contract, snapshot, idempotency_key):
    """Append an idempotent continuity snapshot to the existing event journal."""
    if not isinstance(mission_contract, dict) or not isinstance(snapshot, dict): raise ValueError('canonical mission contract and snapshot must be objects')
    if snapshot.get('suspended') and not (snapshot.get('checkpoint_ref') and snapshot.get('checkpoint_digest')):
        raise ValueError('suspended execution requires a checkpoint reference and digest')
    return emit(home, 'continuity.recorded', mission_contract['mission_id'], {'idempotency_key': idempotency_key, 'snapshot': snapshot}, mission_contract=mission_contract)


def claim_continuity_activity(home, mission, activity_id, round_id, idempotency_key, ownership_observation=None, worktree=None, repaired_ref=None, now=None):
    """Atomically claim one eligible activity; same-key resume is idempotent, competing owners defer."""
    from intel.readiness import continuity_eligibility
    from resilience import can_claim, continuity_snapshot_errors, retry_admission
    from validate import validate
    errors = validate('mission', mission)
    if errors or not mission.get('continuity'): return {'decision':'blocked','why':'invalid or legacy mission contract'}
    if not isinstance(ownership_observation, dict) or not isinstance(ownership_observation.get('claims'), list) or not worktree:
        return {'decision':'defer','why':'current ownership observation or isolated worktree unknown'}
    try:
        checked = datetime.fromisoformat(ownership_observation['checked_at'].replace('Z','+00:00'))
        valid_until = datetime.fromisoformat(ownership_observation['valid_until'].replace('Z','+00:00'))
        observed_now = datetime.fromisoformat((now or _now()).replace('Z','+00:00'))
        if checked.tzinfo is None or valid_until.tzinfo is None or observed_now.tzinfo is None or checked > observed_now or valid_until <= observed_now:
            raise ValueError('stale ownership observation')
    except (KeyError, TypeError, ValueError):
        return {'decision':'defer','why':'ownership observation is missing, malformed or stale'}
    for scope in mission['scope']:
        conflicts = can_claim(ownership_observation['claims'], {'role':'executor','scope':scope,'agent':'jarvis:'+mission['mission_id'],'worktree':worktree})
        if conflicts: return {'decision':'defer','why':'ownership conflict: '+ '; '.join(conflicts)}
    path = Path(home) / 'events.jsonl'
    with (Path(home) / 'events.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prior = _load_events_locked(home)
        if _recovery_marker(home).exists():
            return {'decision':'blocked','why':'journal tail quarantined; record a validated full snapshot before resuming'}
        mine = [e for e in prior if e['mission'] == mission['mission_id']]
        replay = next((e for e in mine if e['type'] == 'continuity.claimed' and e['data'].get('idempotency_key') == idempotency_key), None)
        if replay:
            if replay['data'].get('mission_digest') != providers.mission_digest(mission):
                return {'decision':'blocked','why':'mission digest changed since claim'}
            if replay['data'].get('activity_id') != activity_id or replay['data'].get('round_id') != round_id:
                return {'decision':'blocked','why':'idempotency key reused for a different claim'}
        snapshot = {}
        for event in mine:
            if event['type'] == 'continuity.recorded': snapshot = event['data'].get('snapshot', snapshot)
        if snapshot:
            snapshot_errors = continuity_snapshot_errors(mission['continuity'], snapshot, mission['scope'], providers.mission_digest(mission), [e['data'] for e in mine if e['type'] == 'continuity.claimed'])
            if snapshot_errors: return {'decision':'blocked','why':'journal snapshot is invalid','details':snapshot_errors}
        if snapshot and snapshot.get('mission_digest') != providers.mission_digest(mission):
            return {'decision':'blocked','why':'checkpoint mission digest differs from the current plan'}
        states = {a['id']: a['status'] for a in snapshot.get('activities', [])}
        failed_state = states.get(activity_id) == 'failed'
        entry = next((a for a in mission['continuity']['activities'] if a['id'] == activity_id), None)
        if entry is None: return {'decision':'blocked','why':'unknown activity'}
        prior_claims = [e['data'] for e in mine if e['type'] == 'continuity.claimed' and e['data'].get('activity_id') == activity_id]
        if replay:
            # Idempotency proves that this exact claim was appended; it does not
            # grant continuing authority after the current execution state changes.
            if snapshot.get('global_blockers') or snapshot.get('suspended'):
                return {'decision':'defer','why':'current snapshot has a global blocker or suspension'}
            current = next((a for a in snapshot.get('activities', []) if a.get('id') == activity_id), {})
            current_status = current.get('status', 'pending')
            replay_attempt = replay['data'].get('attempt')
            replay_allowed = current_status in ('pending', 'running')
            if current_status == 'running' and current.get('attempt') != replay_attempt:
                replay_allowed = False
            elif current_status == 'running':
                # Evaluate dependency and blocker guards as if this owned running
                # activity were pending; only this exact claim may resume it.
                states[activity_id] = 'pending'
            if failed_state:
                observed_refs = {item['ref'] for item in snapshot.get('evidence', []) if item.get('status') == 'observed'}
                retry_claims = [claim for claim in prior_claims if claim.get('idempotency_key') != idempotency_key]
                retry = retry_admission(snapshot.get('failures', []), activity_id, round_id,
                                        replay['data'].get('repair_ref'), False, retry_claims)
                replay_allowed = (replay['data'].get('attempt', 0) > current.get('attempt', 0)
                                  and replay['data'].get('repair_ref') in observed_refs
                                  and retry.get('decision') == 'admit'
                                  and retry.get('attempt') == replay_attempt)
                if replay_allowed:
                    states[activity_id] = 'pending'
            if not replay_allowed:
                return {'decision':'defer','why':'prior claim is no longer authorized by the current activity state'}
            state = dict(snapshot); state['activities'] = states
            admission = continuity_eligibility(mission['continuity'], state, mission['scope'])
            if admission['errors'] or activity_id not in admission['eligible']:
                return {'decision':'defer','why':'activity is no longer eligible','details':admission}
            return {'decision':'resume','claim':replay,'why':'idempotent claim replay remains currently eligible'}
        for e in mine:
            if e['type'] != 'continuity.claimed' or e['data'].get('activity_id') != activity_id: continue
            if states.get(activity_id) not in ('passed','failed','blocked','waived','not_applicable'):
                return {'decision':'defer','why':'activity already claimed','claim':e}
        failures = snapshot.get('failures', [])
        if failed_state:
            observed_refs = {item['ref'] for item in snapshot.get('evidence', []) if item.get('status') == 'observed'}
            if repaired_ref not in observed_refs:
                return {'decision':'defer','attempt':None,'why':'repair reference is not observed in the validated snapshot'}
            retry = retry_admission(failures, activity_id, round_id, repaired_ref, bool(snapshot.get('global_blockers')) or snapshot.get('suspended'), prior_claims)
            if retry['decision'] != 'admit': return retry
        state = dict(snapshot); state['activities'] = states
        if failed_state: state['activities'][activity_id] = 'pending'
        admission = continuity_eligibility(mission['continuity'], state, mission['scope'])
        if admission['errors'] or activity_id not in admission['eligible']:
            return {'decision':'defer','why':'activity is not eligible','details':admission}
        attempt = retry['attempt'] if failed_state else 1 + sum(1 for e in mine if e['type'] == 'continuity.claimed' and e['data'].get('activity_id') == activity_id and e['data'].get('round_id') == round_id)
        if failed_state and attempt != retry['attempt']:
            return {'decision':'circuit_open','attempt':None,'why':'retry attempt already claimed'}
        ev = {'v':EVENT_VERSION,'seq':len(prior)+1,'at':now or _now(),'type':'continuity.claimed','mission':mission['mission_id'],
              'data':{'activity_id':activity_id,'round_id':round_id,'attempt':attempt,'idempotency_key':idempotency_key,'repair_ref':repaired_ref,'mission_digest':providers.mission_digest(mission),'worktree':worktree}}
        with path.open('a') as f: f.write(json.dumps(ev,sort_keys=True)+'\n'); f.flush(); os.fsync(f.fileno())
        return {'decision':'admit','claim':ev,'why':'eligible activity claimed'}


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
    return {'ok': all(v is None or v in SUPPORTED_CONTRACTS for v in vs.values()), 'supported': sorted(SUPPORTED_CONTRACTS),
            'unsupported': sorted(k for k, v in vs.items() if v is not None and v not in SUPPORTED_CONTRACTS),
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


def _smoke_install(target):
    install(target, '0.0.1'); ok = _installed_e2e(target)
    install(target, '0.0.2'); ok = ok and verify_install(target)['ok'] and _installed_e2e(target)
    return ok and rollback(target)['current'] == '0.0.1' and verify_install(target)['ok'] and _installed_e2e(target)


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
    sub.add_parser('doctor'); sub.add_parser('compat'); sub.add_parser('smoke'); sub.add_parser('routing-history')
    e = sub.add_parser('emit'); e.add_argument('type'); e.add_argument('mission'); e.add_argument('--data', default='{}'); e.add_argument('--mission-file', help='canonical mission contract required for continuity.recorded')
    m = sub.add_parser('mission'); m.add_argument('mission')
    q = sub.add_parser('claim'); q.add_argument('mission_file'); q.add_argument('activity'); q.add_argument('round_id'); q.add_argument('idempotency_key'); q.add_argument('--repair-ref'); q.add_argument('--claims-file', required=True); q.add_argument('--worktree', required=True)
    h = sub.add_parser('health'); h.add_argument('analysis', help='JSON from `jarvis intel analyze`')
    sub.add_parser('intel', help='v0.5 engineering intelligence (snapshot/analyze); remaining args go to jarvis_intel.py')
    r = sub.add_parser('route'); r.add_argument('registry'); r.add_argument('--mission', help='canonical mission JSON'); r.add_argument('--context', help='operator admission context JSON'); r.add_argument('--event-mission', help='mission ID for event recording')
    for n in ('install', 'upgrade'):
        i = sub.add_parser(n); i.add_argument('target'); i.add_argument('version')
    rb = sub.add_parser('rollback'); rb.add_argument('target')
    v = sub.add_parser('verify'); v.add_argument('target')
    a = p.parse_args(argv)
    if a.cmd == 'doctor': out = doctor(Path(a.home) if a.home else None)
    elif a.cmd == 'compat': out = compat()
    elif a.cmd == 'smoke': out = smoke()
    elif a.cmd == 'emit':
        payload = json.loads(a.data)
        if a.type == 'continuity.recorded':
            if not a.mission_file: raise SystemExit('continuity.recorded requires --mission-file with the canonical mission JSON')
            contract = json.loads(Path(a.mission_file).read_text())
            if contract.get('mission_id') != a.mission: raise SystemExit('continuity mission ID must match --mission-file')
            out = record_continuity(home_dir(a.home), contract, payload.get('snapshot'), payload.get('idempotency_key'))
        else: out = emit(home_dir(a.home), a.type, a.mission, payload)
    elif a.cmd == 'mission': out = mission_state(home_dir(a.home), a.mission)
    elif a.cmd == 'claim': out = claim_continuity_activity(home_dir(a.home), json.loads(Path(a.mission_file).read_text()), a.activity, a.round_id, a.idempotency_key, json.loads(Path(a.claims_file).read_text()), a.worktree, a.repair_ref)
    elif a.cmd == 'routing-history': out = routing_history(home_dir(a.home))
    elif a.cmd == 'health': out = proactive.health_report(adapters.load_json(a.analysis))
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
