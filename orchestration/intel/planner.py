"""Mission planner: turns a ready issue into a proposed mission contract. It never starts anything.

Reuses economy.py (context budget), providers.py (deterministic lowest-sufficient provider selection,
reserve, `auto_enabled` gate), resilience.py (ownership claims, checkpoints) and the quality profiles.
A mission is a proposal: it carries no authorization, and quota or economy decisions only choose
context size and model tier, never the set of required quality gates.
"""
from economy import context_plan
from providers import POLICY as PROVIDER_POLICY, check_record, select
from validate import validate

GATE_ORDER = ['contract', 'unit', 'integration', 'core_e2e', 'client_e2e', 'e2e', 'independent_review']
GATE_TITLES = {'contract': 'Check the documented contract', 'unit': 'Run focused unit tests', 'integration': 'Run integration tests',
               'core_e2e': 'Run Core API E2E first', 'client_e2e': 'Run Flutter integration E2E after Core', 'e2e': 'Run the affected E2E scenarios',
               'independent_review': 'Independent review by a separate executor'}
ECONOMY_RULES = [
    'choose the lowest sufficient eligible model; defer when none is eligible',
    f'keep the {PROVIDER_POLICY["reserve_percent"]}% operational reserve; never spend it',
    'automatic routing only to providers with auto_enabled true',
    'quota pressure may defer or shrink context, never remove a required quality gate or acceptance criterion',
    'unmeasured tokens and time are reported as null, never estimated',
]


def provider_selection(complexity, registry, now=None, suspended=False, operator_authorized=False):
    if registry is None: return {'decision': 'defer', 'candidate': None, 'why': 'no provider registry supplied; availability unknown'}
    errors = [f'{r.get("provider")}: {e}' for r in registry for e in check_record(r)]
    if errors: return {'decision': 'defer', 'candidate': None, 'why': 'invalid provider registry: ' + '; '.join(errors)}
    return select(registry, complexity, now, suspended, operator_authorized)


def build_steps(issue, gates):
    steps = [{'id': 's1', 'title': 'Reopen the contract: read source refs, specs and existing coverage', 'gate': None},
             {'id': 's2', 'title': f'Write a failing test per acceptance criterion ({len(issue["acceptance_criteria"])})', 'gate': None},
             {'id': 's3', 'title': 'Implement the smallest change that passes, then refactor safely', 'gate': None}]
    for g in sorted(gates, key=GATE_ORDER.index):
        steps.append({'id': f's{len(steps) + 1}', 'title': GATE_TITLES[g], 'gate': g})
    steps.append({'id': f's{len(steps) + 1}', 'title': 'Write a checkpoint and the execution handoff record', 'gate': None})
    return steps


def build_roles(gates):
    roles = [{'role': 'coordinator', 'responsibility': 'owns the mission, records evidence and decides completion', 'independent_of': None},
             {'role': 'executor', 'responsibility': 'implements within the declared scope in an isolated worktree', 'independent_of': None}]
    if 'independent_review' in gates:
        roles.append({'role': 'reviewer', 'responsibility': 'reviews the change without having executed it', 'independent_of': 'executor'})
    return roles


def build_continuity(issue, gates):
    criteria = [{'id': f'AC-{i:03d}', 'acceptance_index': i - 1, 'required': True}
                for i, _ in enumerate(issue['acceptance_criteria'], 1)]
    activities = [{'id': 'contract', 'depends_on': [], 'criteria': [], 'scope': issue['scope'], 'required': True}]
    impl_ids = []
    for c in criteria:
        tid, iid = f'test:{c["id"]}', f'implementation:{c["id"]}'
        activities.extend([{'id': tid, 'depends_on': ['contract'], 'criteria': [c['id']], 'scope': issue['scope'], 'required': True},
                           {'id': iid, 'depends_on': [tid], 'criteria': [c['id']], 'scope': issue['scope'], 'required': True}])
        impl_ids.append(iid)
    prior = list(impl_ids)
    for gate in sorted(gates, key=GATE_ORDER.index):
        aid = f'gate:{gate}'
        activities.append({'id': aid, 'depends_on': prior, 'criteria': [], 'scope': issue['scope'], 'required': True})
        prior = [aid]
    activities.append({'id': 'checkpoint', 'depends_on': prior, 'criteria': [c['id'] for c in criteria], 'scope': issue['scope'], 'required': True})
    return {'version': '1.0', 'criteria': criteria, 'activities': activities}


def plan_mission(issue, readiness_rec, assessment, deps_report, registry=None, now=None, suspended=False, operator_authorized=False):
    """Returns {'mission': contract} for a ready, assessable issue, else {'mission': None, 'refused': [...]}. Always offline."""
    refused = []
    if readiness_rec['status'] != 'ready':
        refused = [f'{r["code"]}: {r["detail"]}' for r in readiness_rec['reasons']] or [f'status is {readiness_rec["status"]}']
    for k in ('risk', 'complexity'):
        if assessment[k]['level'] == 'unknown': refused.append(f'{k} unknown: ' + '; '.join(assessment[k]['signals']))
    if refused: return {'mission': None, 'refused': refused}
    iid, level = issue['id'], assessment['complexity']['level']
    gates = sorted(assessment['gates'], key=GATE_ORDER.index)
    hyps = [{'id': h['depends_on'], 'kind': 'hypothesis', 'basis': h['basis']} for h in deps_report['hypotheses'] if h['from'] == iid]
    mission = {
        'contract_version': '1.0', 'mission_id': f'mission-{iid}', 'state': 'proposed', 'objective': issue['title'],
        'source_refs': [{'kind': 'issue', 'ref': issue['source_ref']}] + [{'kind': 'spec', 'ref': s['url']} for s in issue['specs']],
        'dependencies': {'explicit': deps_report['deps'].get(iid, []), 'hypotheses': hyps},
        'scope': issue['scope'], 'acceptance_criteria': issue['acceptance_criteria'],
        'continuity': build_continuity(issue, gates),
        'steps': build_steps(issue, gates), 'roles': build_roles(gates),
        'quality_gates': {'profiles': assessment['risk']['profiles'], 'gates': gates, 'spec_required_gates': assessment['spec_required_gates']},
        'risk': {'level': assessment['risk']['level'], 'signals': assessment['risk']['signals'], 'basis': assessment['risk']['basis'], 'human_review': assessment['risk']['review']},
        'complexity': {'level': level, 'signals': assessment['complexity']['signals']},
        'context_budget': context_plan(level),
        'economy_policy': {'additional_cost_brl': 0, 'reserve_percent': PROVIDER_POLICY['reserve_percent'],
                           'provider_selection': provider_selection(level, registry, now, suspended, operator_authorized), 'rules': ECONOMY_RULES},
        'resilience': {'checkpoint_required': True, 'isolated_worktree_required': True,
                       'ownership_claims': [{'role': f'executor:{iid}', 'scope': s, 'advisory': True} for s in issue['scope']]},
    }
    errors = validate('mission', mission)
    return {'mission': None, 'refused': errors} if errors else {'mission': mission, 'refused': []}
