#!/usr/bin/env python3
"""Jarvis engineering intelligence (v0.5): offline, read-only analysis of backlog, specs and evidence.

snapshot: normalize a Linear export (+ GitHub PRs, execution records) into a snapshot JSON.
analyze:  readiness, dependency graph, risk, missions, reconciliation and priority from a snapshot.
Nothing here writes to Linear or GitHub, starts an agent, or merges anything.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intel import adapters, contracts, pipeline
from validate import _time


def cmd_snapshot(a):
    prs, queried = [], set(a.gh_repo or [])
    for spec in a.prs or []:
        repo, _, path = spec.partition('=')
        queried.add(repo)
        prs += [contracts.normalize_pr(p, repo) for p in adapters.load_json(path)]
    truncated = []
    for repo in a.gh_repo or []:
        got = adapters.fetch_prs(repo, a.gh_limit)
        prs += got
        if len(got) >= a.gh_limit: truncated.append(repo)  # the window may hide older PRs
    label_repos = dict(x.split('=', 1) for x in a.label_repo or [])
    snap = contracts.build_snapshot(
        adapters.load_linear_export(a.linear), prs, adapters.load_json(a.executions) if a.executions else (),
        adapters.load_json(a.repositories) if a.repositories else None,
        {'linear': {'kind': 'export', 'ref': Path(a.linear).name}, 'github': {'kind': 'gh-read-only' if a.gh_repo else 'export', 'repos': sorted(queried), **({'truncated': sorted(truncated)} if truncated else {})},
         **({'executions': {'kind': 'export', 'ref': Path(a.executions).name}} if a.executions else {})},
        label_repos, datetime.now(timezone.utc).isoformat() if a.stamp else None)
    print(json.dumps(snap, indent=1, sort_keys=True))


def cmd_analyze(a):
    snap = adapters.load_json(a.snapshot)
    res = pipeline.analyze(snap, adapters.load_json(a.context) if a.context else {}, adapters.load_json(a.providers) if a.providers else None,
                           _time(a.now) if a.now else None, adapters.load_json(a.benefit) if a.benefit else None)
    print(pipeline.summary(res) if a.format == 'text' else json.dumps(res, indent=1, sort_keys=True))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('snapshot'); s.set_defaults(fn=cmd_snapshot)
    s.add_argument('--linear', required=True, help='Linear export JSON (list_issues/get_issue payloads)')
    s.add_argument('--gh-limit', type=int, default=100, help='max PRs per repo; a full window marks the repo truncated')
    s.add_argument('--prs', action='append', metavar='REPO=FILE', help='gh pr list --json export for REPO')
    s.add_argument('--gh-repo', action='append', metavar='OWNER/NAME', help='fetch PRs read-only through gh')
    s.add_argument('--executions'); s.add_argument('--repositories')
    s.add_argument('--label-repo', action='append', metavar='LABEL=REPO'); s.add_argument('--stamp', action='store_true', help='record acquisition time (non-deterministic output)')
    n = sub.add_parser('analyze'); n.set_defaults(fn=cmd_analyze)
    n.add_argument('snapshot'); n.add_argument('--context'); n.add_argument('--providers'); n.add_argument('--benefit', help='JSON {issue: ordinal} of human-supplied known benefit')
    n.add_argument('--now'); n.add_argument('--format', choices=('json', 'text'), default='json')
    a = p.parse_args()
    a.fn(a)


if __name__ == '__main__': main()
