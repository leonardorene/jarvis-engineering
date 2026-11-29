#!/usr/bin/env python3
"""Economy helpers: minimal-context bootstrap plan, progressive recall plan, consumption per accepted delivery."""
import argparse
import json
from pathlib import Path

from validate import ROOT, validate_metrics_against_execution

POLICY = json.loads((ROOT / 'contracts/economy-policy.json').read_text())


def context_plan(complexity, cwd='"$PWD"', query='"<question>"'):
    """Bootstrap at the complexity's budget; search stages are opt-in, each only if the last was insufficient."""
    cli = POLICY['memory_cli']
    budgets = POLICY['progressive_search_budgets_tokens']
    return {'bootstrap': f'{cli} bootstrap --cwd {cwd} --budget {POLICY["bootstrap_budget_tokens"][complexity]}',
            'search_stages': [f'{cli} search --cwd {cwd} --budget {b} {query}' for b in budgets],
            'rule': POLICY['progression_rule']}


def delivery_report(deliveries):
    """deliveries: [{'execution': rec, 'metrics': rec|None}].

    Accepted = execution complete; telemetry is not required for acceptance. Measured = accepted and metrics valid
    against the execution with tokens known. Averages use measured deliveries only and are null when none exist.
    Delegations are reported as-is and are not attempts.
    """
    rows = []
    for d in deliveries:
        ex, m = d['execution'], d.get('metrics')
        accepted = ex['state'] == 'complete'
        valid = m is not None and not validate_metrics_against_execution(m, ex)
        tin, tout = (m or {}).get('tokens_input'), (m or {}).get('tokens_output')
        measured = accepted and valid and tin is not None and tout is not None
        rows.append({'task_id': ex['task']['id'], 'accepted': accepted, 'measured': measured,
                     'tokens': tin + tout if measured else None,
                     'elapsed_seconds': m['elapsed_seconds'] if measured else None,
                     'delegations': m['delegations'] if accepted and valid else None})
    acc = [r for r in rows if r['accepted']]
    meas = [r for r in rows if r['measured']]
    tokens = sum(r['tokens'] for r in meas) if meas else None
    known_elapsed = [r['elapsed_seconds'] for r in meas]
    elapsed = sum(known_elapsed) if meas and None not in known_elapsed else None
    return {'submitted': len(rows), 'accepted': len(acc), 'measured': len(meas),
            'tokens_total_measured': tokens, 'elapsed_seconds_total_measured': elapsed,
            'tokens_per_measured_delivery': tokens / len(meas) if tokens is not None else None,
            'elapsed_per_measured_delivery': elapsed / len(meas) if elapsed is not None else None, 'deliveries': rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('context'); c.add_argument('complexity', choices=('low', 'medium', 'high'))
    r = sub.add_parser('report'); r.add_argument('pairs', nargs='+', help='execution.json:metrics.json (metrics may be empty)')
    a = p.parse_args()
    if a.cmd == 'context': print(json.dumps(context_plan(a.complexity), indent=2)); return
    ds = []
    for pair in a.pairs:
        e, _, m = pair.partition(':')
        ds.append({'execution': json.loads(Path(e).read_text()), 'metrics': json.loads(Path(m).read_text()) if m else None})
    print(json.dumps(delivery_report(ds), indent=2))


if __name__ == '__main__': main()
