#!/usr/bin/env python3
"""Provider state registry checks, operating mode and deterministic candidate selection (offline, no network)."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
import math
import unicodedata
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
    if len({provider_identity(r['provider']) or r['provider'] for r in records}) != len(records): return deferred('provider registry has duplicate providers')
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


def provider_identity(name):
    """Canonical provider identity (the single resolver every policy lookup uses), or None for an unknown identity. Normalizes Unicode
    (NFKC), drops invisible format characters, case-folds and collapses space, hyphen and underscore runs, then matches the explicit
    `provider_aliases`; `synthetic_providers` are explicitly authorized test stand-ins. Anything else is unknown and never admitted."""
    if not isinstance(name, str): return None
    key = ''.join(c for c in unicodedata.normalize('NFKC', name) if unicodedata.category(c) != 'Cf')
    key = re.sub(r'[\s_\-]+', ' ', key.strip().casefold())
    for canonical, aliases in POLICY['provider_aliases'].items():
        if key in aliases: return canonical
    return key if key in POLICY['synthetic_providers'] else None


def _num(v):
    """A real, finite number (bool, NaN, inf, strings and None are not)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _text(v): return isinstance(v, str) and bool(v.strip())


def budget_problems(rec):
    """Structural rules of the optional native `budget` block; shared by `check_record` and by every gate through `quota_view`, so no
    path can read a budget that `check_record` would reject. Providers without a verified native unit and window set accept no budget."""
    b, errors = rec['budget'], []
    prov = provider_identity(rec['provider'])
    verified, required = POLICY['native_units'].get(prov), POLICY['native_windows'].get(prov)
    windows = b.get('windows')
    if not isinstance(windows, list) or not windows: return ['budget: windows must be a non-empty list']
    if not required: errors.append(f'budget: {prov} has no declared native windows')
    kinds = [w.get('kind') if isinstance(w, dict) else None for w in windows]
    if required and sorted(map(str, kinds)) != sorted(required):
        errors.append(f'budget: windows must be exactly {sorted(required)} (missing, duplicate or extra window)')
    checked, until = _aware(b.get('checked_at')), _aware(b.get('valid_until'))
    if b.get('origin') == 'unknown' and (b.get('source_ref') or b.get('checked_at')): errors.append('budget: unknown origin cannot carry a source')
    if b.get('origin') != 'unknown' and not (_text(b.get('source_ref')) and checked): errors.append('budget: known origin requires source and time')
    if checked and until:
        if until <= checked or (until - checked).total_seconds() > POLICY['observation_max_validity_seconds']:
            errors.append('budget: validity window is inverted or longer than the policy maximum')
    elif b.get('origin') != 'unknown': errors.append('budget: observation needs checked_at and valid_until')
    if not _text(b.get('account_id')): errors.append('budget: account identity missing')
    elif rec['auth'].get('account_id') != b['account_id']: errors.append('budget: account identity differs from the authenticated account')
    spend = b.get('additional_spend') or {}
    if spend.get('state') == 'disabled' and spend.get('evidence') != 'spend_limit_zero': errors.append('additional_spend: disabled needs spend_limit_zero evidence')
    if spend.get('evidence') == 'spend_limit_zero' and spend.get('state') != 'disabled': errors.append('additional_spend: spend_limit_zero evidence implies disabled')
    if spend.get('origin') == 'unknown' and spend.get('state') != 'unknown': errors.append('additional_spend: unknown origin cannot assert state')
    for w in windows:
        if not isinstance(w, dict): errors.append('budget: window is not an object'); continue
        unit, kind = w.get('unit'), w.get('kind')
        label = f'budget {kind}'
        reset = _aware(w.get('resets_at'))
        if reset is None: errors.append(f'{label}: renewal time missing or not timezone-aware')
        elif checked:
            span = POLICY['window_max_span_seconds'].get(kind)
            if reset <= checked or span is None or (reset - checked).total_seconds() > span: errors.append(f'{label}: renewal is not plausible for this window')
        if unit == 'unknown':
            if any(w.get(k) is not None for k in ('used_percent', 'used', 'limit')): errors.append(f'{label}: unknown unit cannot carry values')
            continue
        if unit not in BUDGET_UNITS: errors.append(f'{label}: unit is not a native unit'); continue
        if verified not in BUDGET_UNITS: errors.append(f'{label}: native unit for {prov} is not verified')
        elif unit != verified: errors.append(f'{label}: unit {unit} does not match the verified unit {verified}')
        if unit == 'percent_of_window':
            if not _num(w.get('used_percent')) or not 0 <= w['used_percent'] <= 100 or w.get('used') is not None or w.get('limit') is not None:
                errors.append(f'{label}: percent unit needs a finite used_percent in 0..100 only')
        elif not _num(w.get('used')) or not _num(w.get('limit')) or w.get('used_percent') is not None or w['limit'] <= 0 or not 0 <= w['used'] <= w['limit']:
            errors.append(f'{label}: {unit} unit needs finite used within a positive limit, never a percentage')
    if verified in ('credits', 'requests'):
        if rec['quota']['used_percent'] is not None or rec['quota']['state'] != 'unknown':
            errors.append('budget: a credit or request budget cannot coexist with a quota percentage or state')
    elif verified == 'percent_of_window':
        five = next((w for w in windows if isinstance(w, dict) and w.get('kind') == 'five_hour'), None)
        q = rec['quota']['used_percent']
        if five and _num(five.get('used_percent')) and (not _num(q) or abs(five['used_percent'] - q) > 0.5): errors.append('budget: percentage conflicts with quota.used_percent')
    return errors


def _window_left(w):
    return 100 - w['used_percent'] if w['unit'] == 'percent_of_window' else 100 * (w['limit'] - w['used']) / w['limit']


def window_reserve(kind):
    """The weekly percentage reserve is distinct from every shorter window's existing limit."""
    return POLICY['reserve_percent'] if kind == 'weekly' else POLICY['short_window_reserve_percent']


def weekly_budget_decision(used_percent, increment_percent=None, latency_margin_percent=None,
                           closing_percent=None, mission_reserve_percent=0, suspended=False):
    """Conservative admission guidance for a percentage-native weekly window; never clears a security suspension."""
    if suspended: return {'decision': 'suspend', 'mode': 'suspended', 'reason': 'security or operator suspension'}
    if not _num(used_percent) or not 0 <= used_percent <= 100:
        return {'decision': 'defer', 'mode': 'unknown', 'reason': 'weekly reading invalid'}
    if used_percent >= POLICY['weekly_suspend_percent']:
        return {'decision': 'suspend', 'mode': 'suspended', 'reason': 'weekly ceiling reached; safety and checkpoint only'}
    mode = ('normal' if used_percent < POLICY['weekly_economy_start_percent'] else
            'economy' if used_percent < POLICY['weekly_full_budget_start_percent'] else 'bounded')
    values = (increment_percent, latency_margin_percent, closing_percent, mission_reserve_percent)
    if not _num(mission_reserve_percent) or mission_reserve_percent < 0:
        return {'decision': 'defer', 'mode': mode, 'reason': 'mission reserve invalid'}
    if mode == 'bounded' or any(v is not None for v in values[:3]):
        if any(not _num(v) or v < 0 for v in values):
            return {'decision': 'defer', 'mode': mode, 'reason': 'complete increment budget required'}
        required = sum(values)
        if used_percent + required > POLICY['weekly_suspend_percent']:
            return {'decision': 'defer', 'mode': mode, 'reason': 'complete increment exceeds weekly capacity'}
    return {'decision': 'admit', 'mode': mode, 'reason': 'weekly capacity available'}


SAMPLE = 'provider sample'  # prefix of every reason raised by `sample_problems`
RESERVE_REASON = 'inside the operational reserve'  # the only native reason under which remaining_percent still reports a number


def sample_problems(obs, now):
    """Late telemetry (J02a G-BI3). An observation that carries the provider sample instant `sampled_at` is aged from it, never from the
    fetch instant `checked_at`: a cached reading re-presented with a newer `checked_at` keeps its original age. Fail-closed when the sample
    time is not an aware ISO string, lies in the future, is older than `observation_max_age_seconds` (exactly the limit is still fresh,
    same boundary as `checked_at`) or postdates its own fetch. Observations without `sampled_at` (v1.0.1) return no problem."""
    if not isinstance(obs, dict) or 'sampled_at' not in obs: return []
    sampled, checked = _aware(obs['sampled_at']), _aware(obs.get('checked_at'))
    if sampled is None: return [f'{SAMPLE} time missing, naive or malformed']
    why = []
    if sampled > now: why.append(f'{SAMPLE} time is in the future')
    elif (now - sampled).total_seconds() > POLICY['observation_max_age_seconds']: why.append(f'{SAMPLE} older than the policy maximum age')
    if checked is None or sampled > checked: why.append(f'{SAMPLE} postdates its fetch instant or the fetch instant is unknown')
    return why


def quota_view(rec, now, weekly_plan=None):
    """Quota-shaped view used by every gate. Legacy records return their own `quota` object untouched. A record with a native budget is
    fail-closed by construction: it is usable only when no reason is found and every required window was evaluated and affirmed.
    Reasons: structure, unknown or unverified unit, observation older than the policy age, renewed window, remaining budget inside the
    20% reserve, or additional paid spend not discarded by fresh evidence. Percent-native providers also keep the legacy quota rules."""
    if 'budget' not in rec:
        late = sample_problems(rec['quota'], now)
        return {**rec['quota'], 'state': 'unknown', 'reasons': late} if late else rec['quota']
    b = rec['budget']
    if not isinstance(b, dict): return {'state': 'unknown', 'used_percent': None, 'origin': 'unknown', 'source_ref': None, 'checked_at': None, 'valid_until': None, 'reasons': ['budget block malformed']}
    view = {'state': 'unknown', 'used_percent': None, 'origin': b.get('origin'), 'source_ref': b.get('source_ref'), 'checked_at': b.get('checked_at'),
            'valid_until': b.get('valid_until'), 'reasons': []}
    why = view['reasons']
    try:
        problems = budget_problems(rec)
        if problems: why += problems; return view
        why += sample_problems(b, now) + sample_problems(rec['quota'], now)
        checked = _aware(b['checked_at'])
        if checked > now or (now - checked).total_seconds() > POLICY['observation_max_age_seconds']: why.append('observation older than the policy maximum age or from the future')
        spend = b['additional_spend']
        s_checked, s_until = _aware(spend['checked_at']), _aware(spend['valid_until'])
        discarded = (spend['state'] == 'disabled' and spend['evidence'] == 'spend_limit_zero' and spend['origin'] == 'telemetry_fresh' and _text(spend['source_ref'])
                     and spend['account_id'] == b['account_id'] and s_checked and s_until and s_checked <= now < s_until
                     and (now - s_checked).total_seconds() <= POLICY['observation_max_age_seconds'])
        if not discarded: why.append('additional paid consumption cannot be ruled out')
        exhausted, evaluated = False, 0
        for w in b['windows']:
            if w['unit'] not in BUDGET_UNITS: why.append(f"{w['kind']}: budget unit unknown"); continue
            if _aware(w['resets_at']) <= now: why.append(f"{w['kind']}: window renewed since the observation"); continue
            evaluated += 1
            left = _window_left(w)
            if left < window_reserve(w['kind']):  # exact reserve boundary remains usable
                why.append(f"{w['kind']}: remaining {w['unit']} {RESERVE_REASON}"); exhausted = exhausted or left <= 0
            if w['kind'] == 'weekly' and w['unit'] == 'percent_of_window' and w['used_percent'] >= POLICY['weekly_suspend_percent']:
                why.append(f"weekly: {RESERVE_REASON}")
            elif w['kind'] == 'weekly' and w['unit'] == 'percent_of_window':
                decision = weekly_budget_decision(w['used_percent'], **(weekly_plan or {}))
                if decision['decision'] != 'admit': why.append(f"weekly: {decision['reason']}")
        if evaluated != len(POLICY['native_windows'][provider_identity(rec['provider'])]) and not why: why.append('required windows were not all evaluated')
        if exhausted: view['state'] = 'exhausted'
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError, ZeroDivisionError):
        why.append('budget block malformed')
    if not why: view['state'] = 'usable'
    return view


def native_percent_usage(rec):
    """Read validated percentage windows centrally, retaining the stricter legacy
    short-window reading. Data only; freshness, source and admission remain separate."""
    if check_record(rec):
        raise ValueError('invalid provider record')
    ident = provider_identity(rec['provider'])
    if POLICY['native_units'].get(ident) != 'percent_of_window' or 'budget' not in rec:
        raise ValueError('native percentage windows required')
    windows = rec['budget']['windows']
    if any(w['unit'] != 'percent_of_window' for w in windows):
        raise ValueError('native percentage observation unavailable')
    used = {w['kind']: w['used_percent'] for w in windows}
    if set(used) != {'five_hour', 'weekly'}:
        raise ValueError('both native percentage windows required')
    legacy = rec['quota']['used_percent']
    if not _num(legacy) or not 0 <= legacy <= 100:
        raise ValueError('legacy short-window observation unavailable')
    used['five_hour'] = max(used['five_hour'], legacy)
    return used


def remaining_percent(rec, now=None):
    """Remaining budget in percent for consumers that plan from a percentage (e.g. `efficiency.plan_budget`): the minimum over the legacy
    quota (when it applies) and every native window. None when it cannot be read; callers must treat None as no budget. Never mixes units."""
    now = now or datetime.now(timezone.utc)
    try:
        left = []
        reasons = quota_view(rec, now).get('reasons') or ()
        if any(r.startswith(SAMPLE) for r in reasons): return None
        if 'budget' in rec and any(not r.endswith(RESERVE_REASON) for r in reasons): return None  # stale, renewed, paid spend, malformed
        if 'budget' not in rec or POLICY['native_units'].get(provider_identity(rec['provider'])) == 'percent_of_window':
            q = rec['quota']
            if q['state'] == 'exhausted': return 0.0
            if not _num(q.get('used_percent')): return None
            left.append(100 - q['used_percent'])
        if 'budget' in rec:
            if budget_problems(rec): return None
            left += [_window_left(w) for w in rec['budget']['windows'] if w['unit'] in BUDGET_UNITS]
        return min(left) if left else None
    except (KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError):
        return None


def check_record(rec):
    """Schema plus source rules: a known state needs a source; unknown origin cannot assert state."""
    errors = validate('provider', rec)
    if errors: return errors
    for name in ('auth', 'availability', 'quota'):
        s = rec[name]
        if s['origin'] == 'unknown' and s['state'] != 'unknown': errors.append(f'{name}: unknown origin cannot assert state')
        if s['state'] != 'unknown' and not (s['source_ref'] and s['checked_at']): errors.append(f'{name}: known state requires source and time')
    up = rec['quota']['used_percent']  # legacy percent quota (Claude, Codex): finite number inside 0..100 or null
    if up is not None and (not _num(up) or not 0 <= up <= 100): errors.append('quota: used_percent must be a finite number within 0..100')
    if 'budget' in rec: errors += budget_problems(rec)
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


def _usable(rec, origins, now, weekly_plan=None):
    """Reasons a provider fails the gates when only the given origins may be trusted. Every protection of the legacy percent quota keeps
    applying to every provider that does not use a credit or request budget; a native budget only ADDS requirements (never replaces them)."""
    why = ['record invalid: ' + e for e in check_record(rec)[:3]]
    if not rec['routing']['auto_enabled']: why.append('not enabled for automatic routing')
    if rec['auth']['state'] != 'authenticated': why.append('not authenticated')
    native = 'budget' in rec
    ident = provider_identity(rec['provider'])
    if ident is None: why.append('provider identity unknown: not an alias of a known provider nor an authorized synthetic provider')
    if ident in POLICY['native_budget_required'] and not native:
        why.append('native budget required: the legacy percent quota does not enable this provider')
    legacy = not native or POLICY['native_units'].get(ident) == 'percent_of_window'
    q = quota_view(rec, now, weekly_plan=weekly_plan)
    checks = [('availability', rec['availability'])]
    if legacy: checks.append(('quota', rec['quota']))
    if native: checks.append(('budget', q))
    for name, s in checks:
        if s['state'] == 'unknown' or effective_origin(s, now) not in origins: why.append(f'{name}: origin not accepted')
    if rec['availability']['state'] != 'usable': why.append('availability: not usable')
    why += [('budget: ' if native else 'quota: ') + r for r in q.get('reasons') or ()]
    lq = rec['quota']
    if legacy and (lq['state'] != 'usable' or not _num(lq['used_percent']) or not 0 <= lq['used_percent'] <= 100 - POLICY['short_window_reserve_percent']):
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
