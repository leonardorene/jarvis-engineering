#!/usr/bin/env python3
"""v0.6 Adaptive Efficiency: capability registry, usage ledger, budget planner, advisors, quota projection.

Offline and deterministic. Nothing is estimated: unmeasured values stay None, cache hits are never treated as proven savings,
and no price is stored anywhere.
"""
import argparse
import json
import math
from pathlib import Path

from validate import ROOT

REGISTRY = json.loads((ROOT / 'contracts/model-capabilities.json').read_text())
POLICY = json.loads((ROOT / 'contracts/efficiency-policy.json').read_text())
PROVIDER_POLICY = json.loads((ROOT / 'contracts/provider-policy.json').read_text())
RESERVE = PROVIDER_POLICY['short_window_reserve_percent']  # legacy default for an unspecified window
TIERS = ['low', 'medium', 'high']
FIELDS = ('task_id', 'agent_id', 'provider', 'model', 'reasoning', 'tokens_input', 'tokens_output', 'context_tokens',
          'elapsed_seconds', 'outcome', 'rework_cycles', 'human_interventions', 'origin')
OUTCOMES = ('accepted', 'rejected', 'in_progress')
ORIGINS = ('observed', 'reported', 'unknown')


# ---- Model Capability Registry -------------------------------------------------------------------------------------
def registry_errors(reg=None):
    """Every capability fact needs an origin; unknown facts must be null, never guessed."""
    reg, errors = reg or REGISTRY, []
    for m in reg['models']:
        if m['tier'] not in TIERS: errors.append(f"{m['model']}: invalid tier")
        for k, v in m['facts'].items():
            if v['origin'] not in ORIGINS: errors.append(f"{m['model']}.{k}: invalid origin")
            if v['origin'] == 'unknown' and v['value'] is not None: errors.append(f"{m['model']}.{k}: unknown origin cannot carry a value")
            if v['origin'] != 'unknown' and not v.get('evidence_ref'): errors.append(f"{m['model']}.{k}: {v['origin']} fact requires evidence_ref")
    return errors


def sufficient_models(complexity, needs=(), reg=None):
    """Models at or above the tier for the complexity whose capability facts include every need (value is True)."""
    reg = reg or REGISTRY
    floor = TIERS.index(complexity)
    ok = [m for m in reg['models'] if TIERS.index(m['tier']) >= floor
          and all(m['facts'].get(n, {}).get('value') is True for n in needs)]
    return sorted(ok, key=lambda m: (TIERS.index(m['tier']), m['provider'], m['model']))


# ---- Usage Ledger ---------------------------------------------------------------------------------------------------
def ledger_errors(entry):
    errors = [f'missing {f}' for f in FIELDS if f not in entry]
    if errors: return errors
    for f in ('task_id', 'agent_id', 'provider', 'model'):
        if not isinstance(entry[f], str) or not entry[f]: errors.append(f'{f} must be a non-empty string')
    for f in ('tokens_input', 'tokens_output', 'context_tokens', 'elapsed_seconds', 'rework_cycles', 'human_interventions'):
        v = entry[f]
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0): errors.append(f'{f} must be null or >= 0')
    if entry['outcome'] not in OUTCOMES: errors.append('invalid outcome')
    if entry['origin'] not in ORIGINS: errors.append('invalid origin')
    return errors


def ledger_append(path, entry):
    errors = ledger_errors(entry)
    if errors: raise ValueError('; '.join(errors))
    with Path(path).open('a') as f: f.write(json.dumps({k: entry[k] for k in FIELDS}, sort_keys=True) + '\n')


def ledger_load(path):
    p = Path(path)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def _sum(rows, key):
    vals = [r[key] for r in rows if r[key] is not None]
    return sum(vals) if vals else None


def aggregate(rows, by):
    """Group by task_id/agent_id/model/provider. Sums are over known values only; None when nothing was measured."""
    groups = {}
    for r in rows: groups.setdefault(r[by], []).append(r)
    out = {}
    for k, g in sorted(groups.items()):
        tin, tout = _sum(g, 'tokens_input'), _sum(g, 'tokens_output')
        acc = [r for r in g if r['outcome'] == 'accepted']
        meas = [r for r in acc if r['tokens_input'] is not None and r['tokens_output'] is not None]
        tokens = sum(r['tokens_input'] + r['tokens_output'] for r in meas) if meas else None
        out[k] = {'entries': len(g), 'accepted': len(acc), 'measured_accepted': len(meas),
                  'tokens_input': tin, 'tokens_output': tout, 'elapsed_seconds': _sum(g, 'elapsed_seconds'),
                  'rework_cycles': _sum(g, 'rework_cycles'), 'human_interventions': _sum(g, 'human_interventions'),
                  'tokens_per_accepted_measured': tokens / len(meas) if tokens is not None else None}
    return out


def compare_models(rows, min_samples=None):
    """Efficiency per model over measured accepted deliveries. Models under the sample floor get no ranking verdict."""
    floor = min_samples or POLICY['min_samples_for_comparison']
    agg, table = aggregate(rows, 'model'), []
    for model, a in agg.items():
        enough = a['measured_accepted'] >= floor
        table.append({'model': model, 'measured_accepted': a['measured_accepted'], 'tokens_per_accepted_measured': a['tokens_per_accepted_measured'],
                      'rework_cycles': a['rework_cycles'], 'comparable': enough})
    comparable = sorted((t for t in table if t['comparable']), key=lambda t: (t['tokens_per_accepted_measured'], t['model']))
    return {'min_samples': floor, 'table': table, 'most_efficient_measured': comparable[0]['model'] if len(comparable) >= 2 else None,
            'note': 'a verdict requires at least two comparable models; token counts are not cost and cache is not proven saving'}


def flag_issues(rows):
    """Excess context, rework and human interventions per task, thresholds from the policy."""
    cap, flags = POLICY['context_excess_tokens'], []
    for r in rows:
        if r['context_tokens'] is not None and r['context_tokens'] > cap:
            flags.append({'task_id': r['task_id'], 'agent_id': r['agent_id'], 'kind': 'context_excess', 'value': r['context_tokens'], 'limit': cap})
    for task, a in aggregate(rows, 'task_id').items():
        if (a['rework_cycles'] or 0) > POLICY['max_rework_cycles']:
            flags.append({'task_id': task, 'kind': 'rework', 'value': a['rework_cycles'], 'limit': POLICY['max_rework_cycles']})
        if (a['human_interventions'] or 0) > POLICY['max_human_interventions']:
            flags.append({'task_id': task, 'kind': 'human_interventions', 'value': a['human_interventions'], 'limit': POLICY['max_human_interventions']})
    return flags


# ---- Budget Planner -------------------------------------------------------------------------------------------------
DEFAULT_JUMP_MARGIN = 2  # p.p.; floor of the jump margin (policy: conservative margins, J02a G-BI2)
BUDGET_WINDOWS = ('five_hour', 'weekly')


def _pp(v): return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def budget_threshold(cap, closing_reserve, samples=None):
    """Stop threshold for one increment, in percentage points of the shared window: `cap - closing_reserve - jump_margin`, where
    jump_margin = max(largest positive delta between consecutive samples of the same window, DEFAULT_JUMP_MARGIN) (`samples`:
    {window: [used_percent, ...]} oldest first). The margin is conservative: a small observed rise never lowers it below the default.
    The work phase is admissible only when the threshold is strictly positive: zero headroom (e.g. cap 3, reserve 1, jump 2) is NOT
    viable as measured and the increment runs in closing-only (documentary) mode. Invalid input fails closed the same way. Pure."""
    def verdict(viable, reason, margin=None, threshold=None):
        return {'viable': viable, 'mode': 'work' if viable else 'closing_only', 'reason': reason, 'cap': cap,
                'closing_reserve': closing_reserve, 'jump_margin': margin, 'threshold': threshold}
    if not (_pp(cap) and _pp(closing_reserve)) or cap < 0 or closing_reserve < 0: return verdict(False, 'invalid input')
    if samples is None: samples = {}
    if not isinstance(samples, dict): return verdict(False, 'invalid input')
    deltas = []
    for seq in samples.values():
        if not isinstance(seq, (list, tuple)) or any(not _pp(v) or not 0 <= v <= 100 for v in seq): return verdict(False, 'invalid input')
        deltas += [b - a for a, b in zip(seq, seq[1:]) if b > a]
    margin = max(deltas + [DEFAULT_JUMP_MARGIN])
    threshold = cap - closing_reserve - margin
    if threshold <= 0: return verdict(False, 'no measurable headroom', margin, threshold)
    return verdict(True, 'headroom above closing reserve and jump margin', margin, threshold)


def _plan_ok(plan):
    """A plan is trusted only when it is exactly what `budget_threshold` would produce for its own cap, reserve and margin."""
    if not isinstance(plan, dict) or not all(_pp(plan.get(k)) for k in ('cap', 'closing_reserve', 'jump_margin', 'threshold')): return False
    cap, res, margin, thr = plan['cap'], plan['closing_reserve'], plan['jump_margin'], plan['threshold']
    viable = thr > 0
    # thr <= cap is implied by res >= 0, margin >= DEFAULT_JUMP_MARGIN and the equality, so it is not a separate guard
    return (res >= 0 and margin >= DEFAULT_JUMP_MARGIN and abs(thr - (cap - res - margin)) <= 1e-9
            and plan.get('viable') is viable and plan.get('mode') == ('work' if viable else 'closing_only'))


def budget_check(plan, readings, reserve=None):
    """In-flight stop decision for a plan from `budget_threshold`. `readings`: [{'five_hour': used, 'weekly': used}, ...] oldest first,
    readings[0] being the baseline at the start of the increment. Returns 'continue', 'defer' or 'close', checked in this order:
    plan forged or inconsistent -> close ('invalid plan'); plan not viable -> close; missing/invalid reading -> defer; then on EVERY
    window, before any reset is considered: a consecutive rise above the jump margin -> close (sudden jump); headroom to each window's account
    reserve below jump_margin + closing_reserve -> close (the next jump could cross the reserve before closing); then a window going
    down (reset) -> defer, the baseline no longer measures this work; spent (largest per-window rise since the baseline) at the
    threshold -> close (the threshold never exceeds the cap); headroom of any window below threshold - spent -> defer (that window,
    not the cap, binds before the stop threshold)."""
    reserve = RESERVE if reserve is None else reserve
    def out(decision, reason, spent=None): return {'decision': decision, 'reason': reason, 'spent': spent}
    if not _plan_ok(plan): return out('close', 'invalid plan')
    if plan['viable'] is not True: return out('close', 'plan not viable: closing-only mode')
    if not isinstance(readings, (list, tuple)) or not readings or any(
            not isinstance(r, dict) or any(not _pp(r.get(w)) or not 0 <= r[w] <= 100 for w in BUDGET_WINDOWS) for r in readings):
        return out('defer', 'reading incomplete or invalid')
    headroom = {w: 100 - (PROVIDER_POLICY['reserve_percent'] if w == 'weekly' and reserve == RESERVE else reserve)
                - readings[-1][w] for w in BUDGET_WINDOWS}
    for w in BUDGET_WINDOWS:
        if any(b[w] - a[w] > plan['jump_margin'] for a, b in zip(readings, readings[1:])): return out('close', f'{w} sudden jump above the margin')
        if headroom[w] < plan['jump_margin'] + plan['closing_reserve']: return out('close', f'{w} closing room to the account reserve exhausted')
    for w in BUDGET_WINDOWS:
        if any(b[w] < a[w] for a, b in zip(readings, readings[1:])): return out('defer', f'{w} window reset since the baseline')
    spent = max(readings[-1][w] - readings[0][w] for w in BUDGET_WINDOWS)
    if spent >= plan['threshold']: return out('close', 'stop threshold reached', spent)
    for w in BUDGET_WINDOWS:
        if headroom[w] < plan['threshold'] - spent: return out('defer', f'{w} window binds before the stop threshold', spent)
    return out('continue', 'below stop threshold', spent)


def plan_budget(complexity, remaining_percent, reserve=None, window='five_hour'):
    """Admit only when remaining quota stays above the operational reserve; unknown remaining quota is never admitted."""
    reserve = (PROVIDER_POLICY['reserve_percent'] if window == 'weekly' else RESERVE) if reserve is None else reserve
    tokens = POLICY['task_budget_tokens'][complexity]
    if remaining_percent is None: return {'admit': False, 'why': 'quota unknown', 'task_budget_tokens': tokens, 'reserve_percent': reserve}
    if remaining_percent < reserve:  # same boundary as providers._usable: exactly the reserve left still preserves it
        return {'admit': False, 'why': 'inside operational reserve', 'task_budget_tokens': tokens, 'reserve_percent': reserve}
    return {'admit': True, 'why': 'above reserve', 'task_budget_tokens': tokens, 'reserve_percent': reserve,
            'spendable_percent': remaining_percent - reserve}


def project_quota(samples, reserve=None, window='five_hour'):
    """samples: [(epoch_seconds, used_percent)] fresh readings of one window. Linear burn needs enough points; else None."""
    reserve = (PROVIDER_POLICY['reserve_percent'] if window == 'weekly' else RESERVE) if reserve is None else reserve
    pts = sorted(samples)
    if len(pts) < POLICY['min_samples_for_projection'] or pts[-1][0] == pts[0][0]:
        return {'projected': False, 'why': 'insufficient samples'}
    rate = (pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0])
    limit = 100 - reserve
    if rate <= 0: return {'projected': True, 'burn_percent_per_hour': rate * 3600, 'seconds_to_reserve': None}
    return {'projected': True, 'burn_percent_per_hour': rate * 3600, 'seconds_to_reserve': max(0, (limit - pts[-1][1]) / rate)}


# ---- Advisors ---------------------------------------------------------------------------------------------------------
def reuse_advice(agents, task):
    """agents: [{'id','provider','workspace','context_tokens','state'}]. Reuse an idle agent in the same workspace with room left."""
    cap = POLICY['context_excess_tokens']
    for a in sorted(agents, key=lambda a: (a['context_tokens'] if a['context_tokens'] is not None else cap, a['id'])):
        if a['state'] == 'idle' and a['workspace'] == task['workspace'] and (a['context_tokens'] is None or a['context_tokens'] < cap):
            return {'action': 'reuse', 'agent_id': a['id'], 'why': 'idle agent in the same workspace within the context cap'}
    return {'action': 'create', 'agent_id': None, 'why': 'no reusable agent; create only with an isolated workspace and independent responsibility'}


def parallelism_advice(tasks):
    """tasks: [{'id','depends_on':[],'files':[]}]. Batches of tasks with satisfied dependencies and no overlapping files."""
    done, pending, batches = set(), {t['id']: t for t in tasks}, []
    while pending:
        ready = sorted(t for t, v in pending.items() if all(d in done for d in v['depends_on']))
        if not ready: return {'batches': batches, 'blocked': sorted(pending), 'why': 'dependency cycle or unknown dependency'}
        batch, used = [], set()
        for t in ready:
            files = set(pending[t]['files'])
            if files & used: continue
            batch.append(t); used |= files
        batches.append(batch); done.update(batch)
        for t in batch: del pending[t]
    return {'batches': batches, 'blocked': [], 'why': 'ok'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('aggregate'); a.add_argument('ledger'); a.add_argument('--by', choices=('task_id', 'agent_id', 'model', 'provider'), default='model')
    c = sub.add_parser('compare'); c.add_argument('ledger')
    f = sub.add_parser('flags'); f.add_argument('ledger')
    b = sub.add_parser('budget'); b.add_argument('complexity', choices=TIERS); b.add_argument('--remaining', type=float)
    r = sub.add_parser('registry')
    x = p.parse_args()
    if x.cmd == 'aggregate': out = aggregate(ledger_load(x.ledger), x.by)
    elif x.cmd == 'compare': out = compare_models(ledger_load(x.ledger))
    elif x.cmd == 'flags': out = flag_issues(ledger_load(x.ledger))
    elif x.cmd == 'budget': out = plan_budget(x.complexity, x.remaining)
    else: out = {'errors': registry_errors(), 'models': [m['model'] for m in REGISTRY['models']]}
    print(json.dumps(out, indent=2))


if __name__ == '__main__': main()
