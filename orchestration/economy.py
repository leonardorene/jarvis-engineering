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
    """deliveries: [{'execution': rec, 'metrics': rec|None}]. Totals are null unless every accepted delivery is measured."""
    rows = []
    for d in deliveries:
        ex, m = d['execution'], d.get('metrics')
        accepted = ex['state'] == 'complete' and m is not None and not validate_metrics_against_execution(m, ex)
        tin, tout = (m or {}).get('tokens_input'), (m or {}).get('tokens_output')
        rows.append({'task_id': ex['task']['id'], 'accepted': accepted,
                     'tokens': tin + tout if accepted and tin is not None and tout is not None else None,
                     'elapsed_seconds': (m or {}).get('elapsed_seconds') if accepted else None,
                     'attempts': (m or {}).get('delegations') if accepted else None})
    acc = [r for r in rows if r['accepted']]

    def total(key):
        return sum(r[key] for r in acc) if acc and all(r[key] is not None for r in acc) else None
    tokens, elapsed = total('tokens'), total('elapsed_seconds')
    return {'accepted': len(acc), 'submitted': len(rows), 'tokens_total': tokens, 'elapsed_seconds_total': elapsed,
            'tokens_per_accepted': tokens / len(acc) if tokens is not None else None,
            'elapsed_per_accepted': elapsed / len(acc) if elapsed is not None else None, 'deliveries': rows}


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
