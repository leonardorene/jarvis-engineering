import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from intel import adapters, contracts, graph, pipeline, risk

FIX = Path(__file__).resolve().parents[1] / 'intel' / 'fixtures'


def snapshot():
    prs = [contracts.normalize_pr(p, 'o/r') for p in adapters.load_json(FIX / 'prs.json')]
    return contracts.build_snapshot(adapters.load_linear_export(FIX / 'backlog.json'), prs, adapters.load_json(FIX / 'executions.json'))


def context(): return adapters.load_json(FIX / 'context.json')
def registry(): return adapters.load_json(Path(__file__).resolve().parents[1] / 'examples' / 'providers-2026-11-29.json')
