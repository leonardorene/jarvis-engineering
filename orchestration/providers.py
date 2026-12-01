#!/usr/bin/env python3
"""Provider state registry checks, operating mode and deterministic candidate selection (offline, no network)."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path
import posixpath
import re

from validate import ROOT, _time, validate

POLICY = json.loads((ROOT / 'contracts/provider-policy.json').read_text())
TIERS = ['low', 'medium', 'high']
LEVELS = ['low', 'medium', 'high', 'xhigh']


def mission_digest(mission):
    """`sha256:` over canonical JSON (sorted keys, no whitespace, UTF-8, no NaN) of the mission the context was prepared for."""
    encoded = json.dumps(mission, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    return 'sha256:' + hashlib.sha256(encoded).hexdigest()


def _aware(value):
    """Timezone-aware datetime from an ISO-8601 string, or None (naive, malformed or out of range)."""
    if not isinstance(value, str): return None
    try: t = _time(value)
    except (TypeError, ValueError, OverflowError): return None
    return t if t.tzinfo is not None and t.utcoffset() is not None else None


def _fresh_fact(fact, now):
    """An observation is fresh when it names a source and `checked_at <= now < valid_until` (aware times, checked before until)."""
    if not isinstance(fact, dict) or not isinstance(fact.get('source_ref'), str) or not fact['source_ref'].strip(): return False
    checked, until = _aware(fact.get('checked_at')), _aware(fact.get('valid_until'))
    return bool(checked and until and checked <= now < until)


GLOB = re.compile(r'[*?\[{]')


def norm_scope(scope):
    """Full normalized scope string: backslashes as `/`, `posixpath.normpath` (collapses `./`, `//`, `a/../b`), no leading or
    trailing `/` (scopes are repository-relative, so `/x` and `x` are the same area), case-folded (case-insensitive file systems
    exist, so case variants must collide). The repository root is ''. Used as-is for EQUALITY; globs stay literal here."""
    s = posixpath.normpath(scope.strip().replace('\\', '/') or '.').lstrip('/').casefold()
    return '' if s == '.' else s


def _scope_key(scope):
    """(literal prefix before the first glob character, is_glob) of the normalized scope; only for OVERLAP decisions."""
    s = norm_scope(scope)
    m = GLOB.search(s)
    return (s[:m.start()], True) if m else (s, False)


def scopes_overlap(a, b):
    """Conservative overlap of normalized scopes: equal paths, one inside the other, a glob whose literal prefix is a prefix of the
    other side, the repository root, or a path that escapes the repository (`../`)."""
    (x, gx), (y, gy) = _scope_key(a), _scope_key(b)
    if x == '..' or x.startswith('../') or y == '..' or y.startswith('../'): return True  # escapes the repository: fail closed
    if gx or gy:
        lx, ly = (x if gx else x + '/'), (y if gy else y + '/')
        return lx.startswith(ly) or ly.startswith(lx) or not x or not y
    return x == y or x.startswith(y + '/') or y.startswith(x + '/') or not x or not y


def _worktree_key(path): return posixpath.normpath(path.strip().replace('\\', '/')).casefold()


def _context_errors(context, mission, records):
    """Reasons the admission context cannot be used at all (shape, binding, uniqueness, coverage). Empty when usable."""
    errors = validate('route-context', context)
    if errors: return ['route context: ' + e for e in errors[:5]]
    if context['task_id'] != mission['mission_id']: return ['route context: task_id does not match the mission']
    if context['mission_digest'] != mission_digest(mission): return ['route context: mission_digest does not match the mission']
    if not context['required_capabilities']: return ['route context: required_capabilities is empty']
    if len(set(context['required_capabilities'])) != len(context['required_capabilities']): return ['route context: duplicate required capability']
    if not mission['scope']: return ['mission declares no scope']
    keys = [(c['provider'], c['model']) for c in context['candidates']]
    if len(set(keys)) != len(keys): return ['route context: duplicate candidate observation']
    known = {(r['provider'], m['model']) for r in records for m in r['models']}
    unknown = sorted(set(keys) - known)
    if unknown: return [f'route context: candidate {p}/{m} is not in the provider registry' for p, m in unknown]
    for c in context['candidates']:
        if any(v is not None and not isinstance(v, bool) for v in c['capabilities'].values()):  # null = unknown (defers that candidate)
            return [f"route context: {c['provider']}/{c['model']} capabilities must be true, false or null"]
    return []


def admission(records, mission, context, now=None):
    """Route admission against a canonical mission and an operator admission context (`contracts/route-context.schema.json`).
    Per candidate: capabilities, workspace (authorized, read+write, exactly the mission scopes, a worktree), ownership (no
    claim overlapping a mission scope or the worktree), provider auth/availability/quota freshly observed, 20% reserve,
    reasoning level. Selects the lowest sufficient tier. Never dispatches. The context is operator input, not authenticated."""
    now = now or datetime.now(timezone.utc)
    def deferred(*why): return {'decision': 'defer', 'mode': None, 'candidate': None, 'why': '; '.join(why), 'route': None, 'records': []}
    if not isinstance(now, datetime) or now.tzinfo is None: return deferred('admission time must be timezone-aware')
    if not isinstance(mission, dict): return deferred('canonical mission not provided')
    errs = validate('mission', mission)
    if errs: return deferred('mission invalid: ' + '; '.join(errs[:3]))
    if not isinstance(context, dict): return deferred('admission context not provided')
    if not isinstance(records, list) or not records or any(not isinstance(r, dict) or check_record(r) for r in records):
        return deferred('provider registry invalid')
    if len({r['provider'] for r in records}) != len(records): return deferred('provider registry has duplicate providers')
    models = [(r['provider'], m['model']) for r in records for m in r['models']]
    if len(set(models)) != len(models): return deferred('provider registry has duplicate models')
    try: errs = _context_errors(context, mission, records)
    except (TypeError, ValueError, OverflowError): errs = ['route context: malformed']
    if errs: return deferred(*errs)
    ownership = context['ownership']
    if not _fresh_fact(ownership, now): return deferred('ownership observation not fresh')
    claims, required, scopes = ownership['claims'], context['required_capabilities'], mission['scope']
    facts = {(c['provider'], c['model']): c for c in context['candidates']}
    need = TIERS.index(POLICY['complexity_to_tier'][mission['complexity']['level']])
    results = []
    for record in records:
        for model in record['models']:
            if TIERS.index(model['tier']) < need: continue
            why = []
            fact = facts.get((record['provider'], model['model']))
            fresh = _fresh_fact(fact, now)
            if fact is None: why.append('no candidate observation')
            elif not fresh: why.append('candidate observation not fresh')
            supported = bool(fresh and all(fact['capabilities'].get(cap) is True for cap in required))
            if fresh and not supported: why.append('capabilities unknown or unsupported: ' + ', '.join(c for c in required if fact['capabilities'].get(c) is not True))
            authorized = False
            if fresh:
                ws = fact['workspace']
                problems = []
                if ws['authorized'] is not True: problems.append('workspace not authorized')
                if not {'read', 'write'} <= set(ws['permissions']): problems.append('read+write permission not granted')
                if {norm_scope(s) for s in ws['scopes']} != {norm_scope(s) for s in scopes}: problems.append('authorized scopes differ from the mission scopes')
                for claim in claims:  # every overlapping claim blocks: the declared agent is unauthenticated, so no self-exemption
                    hit = [s for s in scopes if scopes_overlap(s, claim['scope'])]
                    if hit: problems.append(f"scope {hit[0]} overlaps a claim by {claim['agent']}")
                    if 'worktree' in claim and _worktree_key(claim['worktree']) == _worktree_key(ws['worktree']):
                        problems.append(f"worktree claimed by {claim['agent']}")
                authorized = not problems
                why += problems
            why += _usable(record, ('telemetry_fresh',), now)
            auth = record['auth']
            qv = quota_view(record, now)
            checked, q_checked, q_until = _aware(auth['checked_at']), _aware(qv['checked_at']), _aware(qv['valid_until'])
            if auth['origin'] != 'telemetry_fresh' or not checked or checked > now: why.append('authentication not freshly observed')
            elif not (q_checked and q_until) or now - checked > q_until - q_checked:
                why.append('authentication observation older than the quota freshness window')
            for name in ('availability', 'quota'):
                s = record[name] if name == 'availability' else qv
                if not _fresh_fact(s, now) or s['origin'] != 'telemetry_fresh': why.append(f'{name}: observation not fresh')
            levels = model['reasoning']
            effort = next((level for level in LEVELS[LEVELS.index(mission['complexity']['level']):] if level in levels), None)
            if effort is None: why.append('reasoning level unavailable')
            def status(name):
                s = record[name] if name == 'availability' else qv
                return {'state': 'usable' if s['state'] == 'usable' else 'unavailable' if s['state'] in ('unavailable', 'exhausted') else 'unknown',
                        'source': 'traycer_fresh' if s['origin'] == 'telemetry_fresh' else 'traycer_cached' if s['origin'] == 'telemetry_cached' else 'unavailable',
                        'source_ref': s['source_ref'], 'checked_at': s['checked_at'], 'valid_until': s['valid_until']}
            route = {'contract_version': '1.0', 'task_id': mission['mission_id'], 'candidate': {'provider': record['provider'], 'model': model['model'], 'reasoning': effort},
                     'capabilities_supported': supported, 'workspace_authorized': authorized, 'availability': status('availability'), 'quota': status('quota'),
                     'decision': 'defer' if why else 'admit', 'rationale': '; '.join(dict.fromkeys(why)) if why else 'eligible candidate'}
            try: invalid = validate('route', route, now)
            except (TypeError, ValueError, OverflowError): invalid = ['unparseable time']
            if invalid: route['decision'], route['rationale'] = 'defer', 'route contract validation failed: ' + '; '.join(invalid[:3])
            results.append((TIERS.index(model['tier']), record['provider'], model['model'], route))
    results.sort(key=lambda x: x[:3])
    selected = next((x[3] for x in results if x[3]['decision'] == 'admit'), None)
    mode = provider_modes(records, now)[0]
    return {'decision': 'admit' if selected else 'defer', 'mode': mode, 'candidate': selected['candidate'] if selected else None,
            'why': 'lowest sufficient eligible model' if selected else 'no eligible candidate' if results else 'no model of a sufficient tier',
            'route': selected, 'records': [x[3] for x in results]}


BUDGET_UNITS = ('percent_of_window', 'credits', 'requests')


def _budget_errors(rec):
    """Shape rules for the optional native `budget` block. A record without it keeps the legacy percent `quota` rules unchanged."""
    b, errors = rec['budget'], []
    verified = POLICY['native_units'].get(rec['provider'])
    for w in b['windows']:
        unit, label = w['unit'], f"budget {w['kind']}"
        if unit == 'unknown':
            if any(w.get(k) is not None for k in ('used_percent', 'used', 'limit')): errors.append(f'{label}: unknown unit cannot carry values')
            continue
        if verified not in BUDGET_UNITS: errors.append(f'{label}: native unit for {rec["provider"]} is not verified')
        elif unit != verified: errors.append(f'{label}: unit {unit} does not match the verified unit {verified}')
        if unit == 'percent_of_window' and (w.get('used_percent') is None or w.get('used') is not None or w.get('limit') is not None):
            errors.append(f'{label}: percent unit needs used_percent only')
        if unit in ('credits', 'requests') and (w.get('used_percent') is not None or w.get('used') is None or not w.get('limit')):
            errors.append(f'{label}: {unit} unit needs used and a positive limit, never a percentage')
    if len({w['kind'] for w in b['windows']}) != len(b['windows']): errors.append('budget: duplicate window kind')
    if b['origin'] == 'unknown' and (b['source_ref'] or b['checked_at']): errors.append('budget: unknown origin cannot carry a source')
    if b['origin'] != 'unknown' and not (b['source_ref'] and b['checked_at']): errors.append('budget: known origin requires source and time')
    if b['origin'] == 'operator_observed' and not b['valid_until']: errors.append('budget: operator observation requires valid_until')
    if any(w['unit'] in ('credits', 'requests') for w in b['windows']) and rec['quota']['used_percent'] is not None:
        errors.append('budget: a credit or request budget cannot coexist with a quota percentage')
    for w in b['windows']:
        if w['unit'] == 'percent_of_window' and rec['quota']['used_percent'] is not None and w['kind'] in ('five_hour', 'session') \
                and abs(w['used_percent'] - rec['quota']['used_percent']) > 0.5:
            errors.append('budget: percentage conflicts with quota.used_percent')
    return errors


def quota_view(rec, now):
    """Quota-shaped view used by every gate. Legacy records return their own `quota` object untouched. A record with a native
    budget is evaluated per window and fails closed: unknown unit, no fresh telemetry origin, a renewed window (the sample describes
    a window that has ended), remaining budget inside the 20% reserve, or additional paid spend that cannot be ruled out."""
    if 'budget' not in rec: return rec['quota']
    b = rec['budget']
    view = {'state': 'unknown', 'used_percent': None, 'origin': b['origin'], 'source_ref': b['source_ref'], 'checked_at': b['checked_at'], 'valid_until': b['valid_until'], 'reasons': []}
    why = view['reasons']
    if b['additional_spend'] != 'disabled': why.append('additional paid consumption cannot be ruled out')
    exhausted = False
    for w in b['windows']:
        unit = w['unit']
        reset = _aware(w['resets_at'])
        if unit not in BUDGET_UNITS: why.append(f"{w['kind']}: budget unit unknown")
        elif POLICY['native_units'].get(rec['provider']) != unit: why.append(f"{w['kind']}: native unit {unit} is not verified for {rec['provider']}")
        elif reset is None: why.append(f"{w['kind']}: renewal time unknown")
        elif reset <= now: why.append(f"{w['kind']}: window renewed since the observation")
        else:
            left = 100 - w['used_percent'] if unit == 'percent_of_window' else 100 * (w['limit'] - w['used']) / w['limit']
            if left <= POLICY['reserve_percent']:
                why.append(f"{w['kind']}: remaining {unit} inside the operational reserve"); exhausted = exhausted or left <= 0
    if not why: view['state'] = 'usable'
    elif exhausted: view['state'] = 'exhausted'
    return view


def check_record(rec):
    """Schema plus source rules: a known state needs a source; unknown origin cannot assert state."""
    errors = validate('provider', rec)
    if errors: return errors
    for name in ('auth', 'availability', 'quota'):
        s = rec[name]
        if s['origin'] == 'unknown' and s['state'] != 'unknown': errors.append(f'{name}: unknown origin cannot assert state')
        if s['state'] != 'unknown' and not (s['source_ref'] and s['checked_at']): errors.append(f'{name}: known state requires source and time')
    if 'budget' in rec: errors += _budget_errors(rec)
    if rec['quota']['state'] != 'unknown' and rec['quota']['used_percent'] is None and rec['quota']['state'] != 'exhausted' and 'budget' not in rec:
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
    q = quota_view(rec, now)
    for name, s in (('availability', rec['availability']), ('quota', q)):
        if s['state'] == 'unknown' or effective_origin(s, now) not in origins: why.append(f'{name}: origin not accepted')
    if rec['availability']['state'] != 'usable': why.append('availability: not usable')
    if 'budget' in rec: why += ['budget: ' + r for r in q['reasons']]
    elif q['state'] != 'usable' or q['used_percent'] is None or q['used_percent'] > 100 - POLICY['reserve_percent']:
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
