#!/usr/bin/env python3
"""Provider state registry checks, operating mode and deterministic candidate selection (offline, no network)."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path

from validate import ROOT, _time, validate

POLICY = json.loads((ROOT / 'contracts/provider-policy.json').read_text())
TIERS = ['low', 'medium', 'high']
LEVELS = ['low', 'medium', 'high', 'xhigh']


def mission_digest(mission):
    encoded = json.dumps(mission, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    return 'sha256:' + hashlib.sha256(encoded).hexdigest()


def _fresh_fact(fact, now):
    if not isinstance(fact, dict) or not isinstance(fact.get('source_ref'), str) or not fact['source_ref'].strip():
        return False
    try:
        checked, until = _time(fact['checked_at']), _time(fact['valid_until'])
        return checked.tzinfo is not None and until.tzinfo is not None and checked <= now < until and checked < until
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def admission(records, mission, context, now=None):
    """Evaluate trusted operator context per candidate; this function never dispatches."""
    now = now or datetime.now(timezone.utc)
    deferred = {'decision': 'defer', 'mode': None, 'candidate': None, 'why': 'admission context invalid', 'records': []}
    try:
        if now.tzinfo is None or not isinstance(mission, dict) or validate('mission', mission): return deferred
        if not isinstance(context, dict) or context.get('version') != '1.0': return deferred
        if context.get('task_id') != mission['mission_id'] or context.get('mission_digest') != mission_digest(mission): return deferred
        required = context.get('required_capabilities')
        scopes = mission['scope']
        if not scopes or not isinstance(required, list) or not required or any(not isinstance(x, str) or not x.strip() for x in required): return deferred
        ownership = context.get('ownership')
        if not _fresh_fact(ownership, now) or not isinstance(ownership.get('claims'), list): return deferred
        claims = ownership['claims']
        if any(not isinstance(c, dict) or not isinstance(c.get('scope'), str) or not c['scope'] or not isinstance(c.get('agent'), str) or not c['agent'] for c in claims): return deferred
        facts = context.get('candidates')
        if not isinstance(facts, list) or any(not isinstance(x, dict) for x in facts): return deferred
        ids = [(x.get('provider'), x.get('model')) for x in facts]
        if any(not isinstance(p, str) or not p or not isinstance(m, str) or not m for p, m in ids) or len(set(ids)) != len(ids): return deferred
        if not isinstance(records, list) or not records or any(not isinstance(r, dict) or check_record(r) for r in records): return deferred
        if len({r['provider'] for r in records}) != len(records): return deferred
        need = TIERS.index(POLICY['complexity_to_tier'][mission['complexity']['level']])
        results = []
        for record in records:
            for model in record['models']:
                if TIERS.index(model['tier']) < need: continue
                fact = next((x for x in facts if (x['provider'], x['model']) == (record['provider'], model['model'])), None)
                supported = bool(_fresh_fact(fact, now) and isinstance(fact.get('capabilities'), dict) and all(fact['capabilities'].get(cap) is True for cap in required))
                workspace = fact.get('workspace') if isinstance(fact, dict) else None
                authorized = bool(isinstance(workspace, dict) and workspace.get('authorized') is True and workspace.get('permissions') is True and workspace.get('scopes') == scopes)
                agent = fact.get('agent') if isinstance(fact, dict) else None
                if not isinstance(agent, str) or not agent: authorized = False
                for claim in claims:
                    for scope in scopes:
                        a, b = scope.rstrip('/'), claim['scope'].rstrip('/')
                        if claim['agent'] != agent and (a == b or a.startswith(b + '/') or b.startswith(a + '/')): authorized = False
                why = _usable(record, ('telemetry_fresh',), now)
                auth = record['auth']
                if auth['origin'] != 'telemetry_fresh' or not auth['checked_at'] or _time(auth['checked_at']) > now: why.append('authentication not freshly observed')
                for name in ('availability', 'quota'):
                    s = record[name]
                    if not _fresh_fact(s, now) or s['origin'] != 'telemetry_fresh': why.append(f'{name}: observation not fresh')
                levels = model['reasoning']
                effort = next((level for level in LEVELS[LEVELS.index(mission['complexity']['level']):] if level in levels), None)
                if effort is None: why.append('reasoning level unavailable')
                if not supported: why.append('capabilities unknown or unsupported')
                if not authorized: why.append('workspace unauthorized or ownership conflict')
                def status(name):
                    s = record[name]
                    return {'state': 'usable' if s['state'] == 'usable' else 'unavailable' if s['state'] in ('unavailable', 'exhausted') else 'unknown', 'source': 'traycer_fresh' if s['origin'] == 'telemetry_fresh' else 'traycer_cached' if s['origin'] == 'telemetry_cached' else 'unavailable', 'source_ref': s['source_ref'], 'checked_at': s['checked_at'], 'valid_until': s['valid_until']}
                route = {'contract_version': '1.0', 'task_id': mission['mission_id'], 'candidate': {'provider': record['provider'], 'model': model['model'], 'reasoning': effort}, 'capabilities_supported': supported, 'workspace_authorized': authorized, 'availability': status('availability'), 'quota': status('quota'), 'decision': 'defer' if why else 'admit', 'rationale': '; '.join(why) if why else 'eligible candidate'}
                if validate('route', route, now): route['decision'], route['rationale'] = 'defer', 'route contract validation failed'
                results.append((TIERS.index(model['tier']), record['provider'], model['model'], route))
        results.sort(key=lambda x: x[:3])
        selected = next((x[3] for x in results if x[3]['decision'] == 'admit'), None)
        return {'decision': 'admit' if selected else 'defer', 'mode': 'admission', 'candidate': selected['candidate'] if selected else None, 'why': 'lowest sufficient eligible model' if selected else 'no eligible candidate', 'route': selected, 'records': [x[3] for x in results]}
    except (KeyError, TypeError, ValueError, OverflowError):
        return deferred


def check_record(rec):
    """Schema plus source rules: a known state needs a source; unknown origin cannot assert state."""
    errors = validate('provider', rec)
    if errors: return errors
    for name in ('auth', 'availability', 'quota'):
        s = rec[name]
        if s['origin'] == 'unknown' and s['state'] != 'unknown': errors.append(f'{name}: unknown origin cannot assert state')
        if s['state'] != 'unknown' and not (s['source_ref'] and s['checked_at']): errors.append(f'{name}: known state requires source and time')
    if rec['quota']['state'] != 'unknown' and rec['quota']['used_percent'] is None and rec['quota']['state'] != 'exhausted':
        errors.append('quota: usable state requires used_percent')
    for name in ('availability', 'quota'):
        s = rec[name]
        if s['origin'] == 'operator_observed' and not s['valid_until']: errors.append(f'{name}: operator observation requires valid_until')
    if rec['quota']['state'] == 'unknown' and rec['quota']['used_percent'] is not None:
        errors.append('quota: unknown state cannot carry used_percent')
    return errors


def effective_origin(status, now):
    """Downgrade telemetry whose validity lapsed (or that has no expiry) to cached; an expired or open-ended manual observation becomes unknown."""
    valid = status.get('valid_until')
    live = bool(valid) and _time(valid) > now
    if status['origin'] == 'telemetry_fresh': return 'telemetry_fresh' if live else 'telemetry_cached'
    if status['origin'] == 'operator_observed': return 'operator_observed' if live else 'unknown'


def _usable(rec, origins, now):
    """Reasons a provider fails the gates when only the given origins may be trusted."""
    why = []
    if not rec['routing']['auto_enabled']: why.append('not enabled for automatic routing')
    if rec['auth']['state'] != 'authenticated': why.append('not authenticated')
    for name in ('availability', 'quota'):
        s = rec[name]
        if s['state'] == 'unknown' or effective_origin(s, now) not in origins: why.append(f'{name}: origin not accepted')
    if rec['availability']['state'] != 'usable': why.append('availability: not usable')
    q = rec['quota']
    if q['state'] != 'usable' or q['used_percent'] is None or q['used_percent'] > 100 - POLICY['reserve_percent']:
        why.append('quota: exhausted or inside the operational reserve')
    return why


def provider_modes(records, now=None, suspended=False):
    now = now or datetime.now(timezone.utc)
    auto = [r for r in records if not _usable(r, ('telemetry_fresh',), now)]
    manual = [r for r in records if not _usable(r, ('telemetry_fresh', 'operator_observed'), now)]
    if suspended or not manual: mode = 'suspended'
    elif len(auto) >= 2: mode = 'normal'
    elif len(auto) == 1: mode = 'degraded'
    else: mode = 'conservation'
    return mode, auto, manual


def select(records, complexity, now=None, suspended=False, operator_authorized=False):
    """Deterministic: lowest sufficient tier, then provider, then model. Conservation needs explicit operator authorization."""
    now = now or datetime.now(timezone.utc)
    mode, auto, manual = provider_modes(records, now, suspended)
    pool = auto if mode in ('normal', 'degraded') else manual if mode == 'conservation' and operator_authorized else []
    need = TIERS.index(POLICY['complexity_to_tier'][complexity])
    options = sorted((TIERS.index(m['tier']), r['provider'], m['model'], m['reasoning'])
                     for r in pool for m in r['models'] if TIERS.index(m['tier']) >= need)
    reasons = {r['provider']: _usable(r, ('telemetry_fresh',) if mode != 'conservation' else ('telemetry_fresh', 'operator_observed'), now)
               for r in records if r not in pool}
    if not options:
        why = 'suspended' if mode == 'suspended' else 'conservation requires operator authorization' if mode == 'conservation' else 'no sufficient model'
        return {'mode': mode, 'decision': 'defer', 'candidate': None, 'why': why, 'excluded': reasons}
    _, provider, model, levels = options[0]
    effort = next((l for l in LEVELS[LEVELS.index(complexity):] if l in levels), levels[-1] if levels else None)
    return {'mode': mode, 'decision': 'admit', 'candidate': {'provider': provider, 'model': model, 'reasoning': effort},
            'why': 'lowest sufficient eligible model', 'excluded': reasons}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('registry', type=Path, help='JSON array of provider records')
    p.add_argument('--complexity', choices=TIERS, default='low')
    p.add_argument('--suspend', action='store_true')
    p.add_argument('--operator-authorized', action='store_true')
    p.add_argument('--now')
    a = p.parse_args()
    recs = json.loads(a.registry.read_text())
    errors = [f'{r.get("provider")}: {e}' for r in recs for e in check_record(r)]
    if errors: raise SystemExit('\n'.join(errors))
    now = _time(a.now) if a.now else None
    print(json.dumps(select(recs, a.complexity, now, a.suspend, a.operator_authorized), indent=2))


if __name__ == '__main__': main()
