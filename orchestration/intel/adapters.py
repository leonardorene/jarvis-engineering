"""Read-only acquisition adapters. Data in, no state out: no Linear writes, no GitHub mutations.

Linear is reached through the agent-side MCP integration, so this module reads exported JSON
(the `list_issues` / `get_issue` payloads); it holds no credential and makes no network call.
GitHub reuses the existing `gh` login through an allowlisted, read-only command runner.
"""
import json
from pathlib import Path
import subprocess

from intel.contracts import normalize_pr

GH_ALLOWED = {('pr', 'list'), ('pr', 'view')}
PR_FIELDS = 'number,title,state,isDraft,headRefName,body,url,statusCheckRollup,mergedAt,mergeCommit'


class ReadOnlyViolation(Exception):
    pass


def run_gh(args, runner=subprocess.run):
    """Run `gh` only for allowlisted read subcommands; anything else raises before execution."""
    if tuple(args[:2]) not in GH_ALLOWED: raise ReadOnlyViolation(f'gh {" ".join(args[:2])} is not a read-only command')
    r = runner(['gh', *args], capture_output=True, text=True, timeout=60)
    if r.returncode != 0: raise RuntimeError(f'gh failed: {r.stderr.strip()[:200]}')
    return json.loads(r.stdout or 'null')


def fetch_prs(repo, limit=100, runner=subprocess.run):
    """Open and recent pull requests of `owner/name` as normalized records."""
    rows = run_gh(['pr', 'list', '--repo', repo, '--state', 'all', '--limit', str(limit), '--json', PR_FIELDS], runner)
    return [normalize_pr(r, repo) for r in rows]


def load_linear_export(path):
    """Linear export: {'issues': [...]} or a bare list. Per-issue `relations` is optional and its absence stays visible."""
    data = json.loads(Path(path).read_text())
    return data['issues'] if isinstance(data, dict) else data


def load_json(path):
    return json.loads(Path(path).read_text())
