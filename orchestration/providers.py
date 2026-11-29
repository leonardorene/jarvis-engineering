#!/usr/bin/env python3
"""Provider state registry checks, operating mode and deterministic candidate selection (offline, no network)."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from validate import ROOT, _time, validate

POLICY = json.loads((ROOT / 'contracts/provider-policy.json').read_text())
TIERS = ['low', 'medium', 'high']
LEVELS = ['low', 'medium', 'high', 'xhigh']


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
