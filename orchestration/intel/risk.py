"""Risk and complexity, classified separately and deterministically from normalized issues.

Complexity describes structure (how much is specified and touched); risk describes the consequence of
getting it wrong. Neither is an effort, cost or value estimate. Gates come from the existing
`contracts/quality-policy.json` profiles and are only ever unioned with what the spec itself requires:
nothing here removes a requirement, and quota or economy never changes the gate set.
"""
import json
import re

from validate import ROOT

QUALITY = json.loads((ROOT / 'contracts/quality-policy.json').read_text())['profiles']

HIGH_RISK = {
    'money_or_credits': r'\b(payments?|payouts?|stripe|refunds?|credits?|wallet|billing|invoice|pagamentos?|reembolso|cr[eé]ditos?)\b',
    'reservations_or_scheduling': r'\b(reservations?|reserved|reservas?|booking|schedul\w*|reschedul\w*|agendamento|agenda)\b',
    'attendance': r'\b(attendance|presen[cç]a)\b',
    'destructive_action': r'\b(delet\w+|destructive|cancel\w*|remove account|exclu[ií]r|apagar)\b',
    'auth_or_security': r'\b(auth\w*|permissions?|security|secrets?|credentials?|login|session|sess[aã]o)\b',
    'data_migration': r'\b(migrations?|backfill|data loss|pii)\b',
}
MEDIUM_RISK = {
    'user_visible': r'\b(screens?|ui|ux|flows?|journeys?|tela|fluxo)\b',
    'api_contract': r'\b(api|contracts?|endpoints?|schema|response)\b',
}
SPEC_GATES = {
    'unit': r'\bunit tests?\b', 'integration': r'\bintegration tests?\b', 'e2e': r'\be2e\b|end-to-end',
    'core_e2e': r'\bcore (api )?e2e\b', 'client_e2e': r'\b(flutter|client) (integration|e2e)\b',
    'independent_review': r'independent review|revis[aã]o independente',
}
DOC_LABELS = {'docs', 'documentation'}
LEVELS = ('low', 'medium', 'high')
KNOWN_GATES = {g for gates in QUALITY.values() for g in gates}


def explicit_requirements(issue):
    """Human-declared `risk:<level>` and `gate:<name>` labels. Unknown values are reported, never silently applied."""
    labels = [l.lower() for l in issue['labels']]
    levels = [l[5:] for l in labels if l.startswith('risk:')]
    gates = [l[5:] for l in labels if l.startswith('gate:')]
    return {'risk': [l for l in levels if l in LEVELS], 'gates': sorted({g for g in gates if g in KNOWN_GATES}),
            'ignored': sorted([f'risk:{l}' for l in levels if l not in LEVELS] + [f'gate:{g}' for g in gates if g not in KNOWN_GATES])}


def _hits(table, text):
    return sorted(k for k, rx in table.items() if re.search(rx, text, re.I))


def classify_complexity(issue, open_dependencies=0):
    """low / medium / high from specified structure; `unknown` when neither criteria nor scope exist to measure."""
    ac, scope, repos = len(issue['acceptance_criteria']), len(issue['scope']), len(issue['repos'])
    if not ac and not scope: return {'level': 'unknown', 'signals': ['no acceptance criteria or scope to measure']}
    points, signals = 0, []
    for cond, add, why in ((ac >= 7, 2, f'{ac} acceptance criteria'), (4 <= ac < 7, 1, f'{ac} acceptance criteria'),
                           (scope >= 3, 1, f'{scope} scope entries'), (repos >= 2, 1, f'{repos} repositories'),
                           (open_dependencies >= 2, 1, f'{open_dependencies} open dependencies')):
        if cond: points += add; signals.append(why)
    return {'level': 'low' if points <= 1 else 'medium' if points == 2 else 'high', 'signals': signals or ['small, single-area specification']}


def classify_risk(issue):
    """Keyword *heuristic* risk, adjusted by explicit human requirements; always flagged for human review when it matters.

    `basis` is `heuristic` or `explicit`. An explicit `risk:` label may raise the level and, when it names a lower level than the
    keywords found, the higher one is kept and the conflict is flagged (`review: required`): keywords never lower a human's
    requirement and a label never silently lowers a keyword hit. Absent signals on an under-specified issue stay `unknown`.
    """
    r = _heuristic_risk(issue)
    ex = explicit_requirements(issue)
    r['explicit'] = {k: v for k, v in ex.items() if v}
    if ex['risk']:
        want = max(ex['risk'], key=LEVELS.index)
        have = r['level']
        if have == 'unknown' or LEVELS.index(want) > LEVELS.index(have):
            r['level'], r['basis'], r['review'] = want, 'explicit', 'none'
            r['signals'] = r['signals'] + [f'explicit requirement: risk:{want}']
            r['profiles'] = sorted(set(r['profiles']) | ({'high_risk'} if want == 'high' else set()) or {'service_logic'})
            r['provisional'] = False
        elif LEVELS.index(want) < LEVELS.index(have):
            r['review'] = 'required'; r['signals'] = r['signals'] + [f'label risk:{want} is below the keyword heuristic ({have}); higher kept, human to decide']
    return r


def _heuristic_risk(issue):
    text, labels = issue['text'], {l.lower() for l in issue['labels']}
    high, medium = _hits(HIGH_RISK, text), _hits(MEDIUM_RISK, text)
    cross = len(issue['repos']) >= 2
    if not issue['description_present'] or not (issue['acceptance_criteria'] or issue['scope']):
        return {'level': 'unknown', 'signals': ['insufficient specification to judge'], 'profiles': ['service_logic'], 'provisional': True, 'basis': 'heuristic', 'review': 'required'}
    profiles, signals = [], [f'high-risk: {s}' for s in high] + [f'medium: {s}' for s in medium] + (['cross-service'] if cross else [])
    if high: level, profiles = 'high', ['high_risk']
    elif cross or medium: level = 'medium'
    elif labels & DOC_LABELS: level, profiles = 'low', ['contract_only']
    else: level, profiles = 'low', ['service_logic']
    if cross: profiles.append('cross_service')
    if not high and 'user_visible' in medium and not cross: profiles.append('user_journey')
    elif not high and 'api_contract' in medium and not cross and not profiles: profiles.append('integration')
    if level == 'medium' and not profiles: profiles = ['service_logic']
    if level == 'low' and not signals: signals = ['no risk signals found in a specified issue']
    return {'level': level, 'signals': signals, 'profiles': sorted(set(profiles)), 'provisional': False, 'basis': 'heuristic',
            'review': 'recommended' if level == 'low' else 'none'}


def select_gates(profiles, text=''):
    """Union of profile gates and gates the spec text itself demands. Only ever adds."""
    spec = sorted(g for g, rx in SPEC_GATES.items() if re.search(rx, text, re.I))
    base = sorted({g for p in profiles for g in QUALITY[p]})
    return {'profile_gates': base, 'spec_required_gates': spec, 'gates': sorted(set(base) | set(spec))}


def assess(issue, open_dependencies=0):
    risk = classify_risk(issue)
    gates = select_gates(risk['profiles'], issue['text'])
    extra = risk['explicit'].get('gates', [])
    gates = {**gates, 'spec_required_gates': sorted(set(gates['spec_required_gates']) | set(extra)), 'gates': sorted(set(gates['gates']) | set(extra))}
    return {'id': issue['id'], 'risk': risk, 'complexity': classify_complexity(issue, open_dependencies), **gates}
