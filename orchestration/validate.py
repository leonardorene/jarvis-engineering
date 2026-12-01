#!/usr/bin/env python3
"""Offline validator for Jarvis's restricted JSON Schema vocabulary and gates."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _check(value, schema, defs, path='$'):
    if '$ref' in schema:
        return _check(value, defs[schema['$ref'].split('/')[-1]], defs, path)
    errors = []
    types = schema.get('type', [])
    if isinstance(types, str): types = [types]
    matches = {'object': lambda v: isinstance(v, dict), 'array': lambda v: isinstance(v, list),
               'string': lambda v: isinstance(v, str), 'integer': lambda v: isinstance(v, int) and not isinstance(v, bool),
               'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
               'boolean': lambda v: isinstance(v, bool), 'null': lambda v: v is None}
    if types and not any(matches[t](value) for t in types): return [f'{path}: expected {types}']
    if 'const' in schema and value != schema['const']: errors.append(f'{path}: wrong constant')
    if 'enum' in schema and value not in schema['enum']: errors.append(f'{path}: invalid value')
    if isinstance(value, str) and len(value) < schema.get('minLength', 0): errors.append(f'{path}: empty string')
    if isinstance(value, str) and schema.get('format') == 'date-time':
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if parsed.tzinfo is None: raise ValueError('timezone required')
        except ValueError: errors.append(f'{path}: invalid date-time')
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < schema.get('minimum', float('-inf')): errors.append(f'{path}: below minimum')
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > schema.get('maximum', float('inf')): errors.append(f'{path}: above maximum')
    if isinstance(value, dict):
        properties = schema.get('properties', {})
        for key in schema.get('required', []):
            if key not in value: errors.append(f'{path}.{key}: required')
        if schema.get('additionalProperties') is False:
            for key in value.keys() - properties.keys(): errors.append(f'{path}.{key}: unknown field')
        for key, child in properties.items():
            if key in value: errors += _check(value[key], child, defs, f'{path}.{key}')
    if isinstance(value, list) and 'items' in schema:
        for i, item in enumerate(value): errors += _check(item, schema['items'], defs, f'{path}[{i}]')
    return errors


def _time(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def validate(kind, data, now=None):
    schema = json.loads((ROOT/'contracts'/f'{kind}.schema.json').read_text())
    errors = _check(data, schema, schema.get('$defs', {}))
    if errors: return errors
    if kind == 'mission' and data.get('continuity') is not None:
        from resilience import continuity_errors
        errors += continuity_errors(data['continuity'], len(data['acceptance_criteria']), data['scope'])
    if kind == 'execution':
        c = data.get('continuity')
        if c is not None:
            ids = [a['id'] for a in c['activities']]
            if len(ids) != len(set(ids)): errors.append('continuity: duplicate activity state')
            if c['suspended'] and not (c['checkpoint_ref'] and c['checkpoint_digest']): errors.append('continuity: suspension requires a verified checkpoint reference and digest')
            if any(b['activity_id'] not in ids for b in c['local_blockers']): errors.append('continuity: blocker references unknown activity')
            if data['state'] == 'complete' and (c['global_blockers'] or c['local_blockers'] or any(a['status'] not in ('passed','waived','not_applicable') for a in c['activities'])):
                errors.append('continuity: completion has open blockers or activities')
    if kind == 'route':
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None: raise ValueError('now requires timezone')
        for name in ('availability', 'quota'):
            status = data[name]
            if status['state'] != 'unknown' and not status['source_ref']:
                errors.append(f'{name}: known status requires source')
            if status['source'] == 'unavailable' and status['state'] != 'unknown':
                errors.append(f'{name}: unavailable source cannot assert status')
        if data['decision'] == 'admit':
            if not data['capabilities_supported'] or not data['workspace_authorized']:
                errors.append('route: missing capability or authorization')
            for name in ('availability', 'quota'):
                status = data[name]
                if status['state'] != 'usable' or status['source'] != 'traycer_fresh' or not status['source_ref'] or not status['checked_at'] or not status['valid_until'] or _time(status['valid_until']) <= now or _time(status['checked_at']) > now:
                    errors.append(f'{name}: not freshly verified usable')
    if kind == 'metrics':
        fields = ['started_at', 'ended_at', 'elapsed_seconds', 'tokens_input', 'tokens_output',
                  'delegations', 'human_interventions', 'review_cycles', 'rework_cycles']
        fields += [f'{group}.{key}' for group in ('tests', 'acceptance') for key in data[group]]
        measurements = {item['field']: item for item in data['measurements']}
        if len(measurements) != len(data['measurements']): errors.append('metrics: duplicate measurement fields')
        for item in data['measurements']:
            if item['field'] not in fields: errors.append(f'metrics: unknown measured field {item["field"]}')
            if item['source_ref'] not in data['artifacts']: errors.append(f'metrics: missing artifact {item["source_ref"]}')
        for field in fields:
            value = data[field.split('.')[0]] if '.' not in field else data[field.split('.')[0]][field.split('.')[1]]
            if value is not None and (field not in measurements or measurements[field]['status'] != 'observed'):
                errors.append(f'metrics: {field} has no observed source')
        if data['started_at'] and data['ended_at'] and _time(data['ended_at']) < _time(data['started_at']):
            errors.append('metrics: end precedes start')
    if kind == 'cost':
        policy = json.loads((ROOT/'contracts/cost-policy.json').read_text())
        if data['additional_cost_brl'] and not data['authorization_ref']:
            errors.append('cost: additional spend without explicit authorization')
        if data['provider_state'] == 'unavailable' and data['outcome'] != 'blocked':
            errors.append('cost: provider unavailable, route elsewhere or block')
        if data['attempts'] > policy['max_attempts']: errors.append('cost: attempt limit exceeded')
        if data['rework_cycles'] > policy['max_rework_cycles']: errors.append('cost: rework limit exceeded')
        for item in data['context']:
            if item['used_tokens'] is None: continue
            if not item['source_ref']: errors.append(f'cost: context {item["responsibility"]} usage has no source')
            elif item['used_tokens'] > item['budget_tokens']: errors.append(f'cost: context {item["responsibility"]} over budget')
        if data['outcome'] == 'complete' and not data['evidence_refs']:
            errors.append('cost: completion without evidence')
    if kind == 'fallback':
        if data['max_attempts'] != json.loads((ROOT/'contracts/cost-policy.json').read_text())['max_attempts']:
            errors.append('fallback max_attempts differs from cost policy')
        if data['attempt'] > data['max_attempts']: errors.append('fallback attempt limit exceeded')
        if data['previous_agent_id'] == data['new_executor']['agent_id']: errors.append('fallback executor unchanged')
        if data['state'] == 'transferred' and not (data['previous_agent_stopped'] and data['previous_role_released'] and data['new_owner_claim_verified']):
            errors.append('transfer requires stopped and released previous executor and verified new owner')
    if kind == 'execution':
        if len(data.get('required_gates', [])) != len(set(data.get('required_gates', []))):
            errors.append('quality: duplicate required gate')
        if data['ownership']['executor_id'] != data['executor']['agent_id']:
            errors.append('ownership executor differs from executor agent')
        refs = {item['ref']: item['status'] for item in data['evidence']}
        if data.get('continuity') is not None:
            for check in data['acceptance']:
                if check.get('recorded_at') is None: errors.append(f"acceptance.{check['id']}: timestamp required for continuity")
                if check['status'] in ('failed','blocked','not_applicable') and not check.get('reason'):
                    errors.append(f"acceptance.{check['id']}: reason required for {check['status']}")
                if check['status'] == 'waived' and (not check.get('authorization_ref') or refs.get(check.get('authorization_ref')) != 'observed'):
                    errors.append(f"acceptance.{check['id']}: waiver requires observed authorization evidence")
                if check.get('review_ref') and refs.get(check['review_ref']) != 'observed':
                    errors.append(f"acceptance.{check['id']}: review reference is not observed")
        for group in ('tests', 'acceptance'):
            for check in data[group]:
                if check['status'] == 'passed' and refs.get(check['evidence_ref']) != 'observed':
                    errors.append(f'{group}.{check["id"]}: passed without observed evidence')
                if check['required'] and check['status'] in ('waived', 'not_applicable') and check['evidence_ref'] not in refs:
                    errors.append(f'{group}.{check["id"]}: exception without evidence')
        review = data['review']
        if review['required'] and review['status'] in ('passed', 'waived') and review['evidence_ref'] not in refs:
            errors.append('review: missing evidence')
        if review['status'] == 'passed' and refs.get(review['evidence_ref']) != 'observed':
            errors.append('review: passed without observed evidence')
        if review['required'] and review['status'] == 'passed' and data['ownership']['reviewer_id'] in (None, data['ownership']['executor_id']):
            errors.append('review: independent reviewer required')
        if data['state'] == 'complete':
            if not data['acceptance']: errors.append('acceptance: no criteria recorded')
            policy = json.loads((ROOT/'contracts/quality-policy.json').read_text())
            required = policy['profiles'][data['quality_profile']]
            required = set(required) | set(data.get('required_gates', []))
            checks = {check['id']: check for check in data['tests']}
            for gate in required:
                if gate == 'independent_review':
                    if not review['required']: errors.append('quality: independent review required')
                elif gate not in checks or not checks[gate]['required']:
                    errors.append(f'quality: missing required {gate} gate')
            for group in ('tests', 'acceptance'):
                if any(c['required'] and c['status'] not in ('passed', 'waived', 'not_applicable') for c in data[group]):
                    errors.append(f'{group}: required check remains open')
            if review['required'] and review['status'] not in ('passed', 'waived'):
                errors.append('review: required review remains open')
            if data['blockers']: errors.append('complete task has blockers')
        if data['state'] == 'blocked' and not data['blockers']: errors.append('blocked task needs a blocker')
    return errors


def validate_execution_for_mission(mission, execution):
    """Bind a completed execution's declared gates to the immutable mission input."""
    errors = validate('mission', mission) + validate('execution', execution)
    if errors: return errors
    if 'required_gates' not in execution:
        return ['quality: mission gate inventory missing from execution']
    required = set(mission['quality_gates']['gates']) | set(mission['quality_gates']['spec_required_gates'])
    if set(execution['required_gates']) != required:
        errors.append('quality: execution gates differ from mission requirements')
    if execution['quality_profile'] not in mission['quality_gates']['profiles']:
        errors.append('quality: execution profile differs from mission')
    if execution['task']['id'] != mission['mission_id']:
        errors.append('quality: execution task differs from mission')
    if execution['task']['source_ref'] not in {ref['ref'] for ref in mission['source_refs']}:
        errors.append('quality: execution source differs from mission')
    plan = mission.get('continuity')
    runtime = execution.get('continuity')
    if plan is not None and runtime is None: errors.append('continuity: mission plan missing from execution')
    if plan is None and runtime is not None: errors.append('continuity: runtime state without mission plan')
    if plan is not None and runtime is not None:
        expected = {a['id'] for a in plan['activities']}
        actual = {a['id'] for a in runtime['activities']}
        if expected != actual: errors.append('continuity: execution activity inventory differs from mission')
        criterion_ids = {c['id'] for c in plan['criteria']}
        acceptance_ids = {c['id'] for c in execution['acceptance']}
        if criterion_ids != acceptance_ids: errors.append('continuity: acceptance IDs differ from mission plan')
        from resilience import continuity_errors
        errors += continuity_errors(plan, len(mission['acceptance_criteria']), mission['scope'])
        states = {a['id']: a for a in runtime['activities']}
        observed = {e['ref'] for e in execution['evidence'] if e['status'] == 'observed'}
        artifacts = {a['ref'] for a in execution['artifacts']}
        from providers import mission_digest
        if runtime['mission_digest'] != mission_digest(mission): errors.append('continuity: mission digest differs from the canonical plan')
        if not runtime['mission_digest'].startswith('sha256:') or len(runtime['mission_digest']) != 71 or any(ch not in '0123456789abcdef' for ch in runtime['mission_digest'][7:]): errors.append('continuity: mission digest is not SHA-256')
        if runtime['checkpoint_digest'] is not None and (len(runtime['checkpoint_digest']) != 64 or any(ch not in '0123456789abcdef' for ch in runtime['checkpoint_digest'])): errors.append('continuity: checkpoint digest is not SHA-256')
        if runtime['checkpoint_ref'] and runtime['checkpoint_ref'] not in artifacts:
            errors.append('continuity: checkpoint reference missing from artifacts')
        for activity in runtime['activities']:
            if activity['status'] in ('passed','failed','waived','not_applicable') and activity['evidence_ref'] not in observed:
                errors.append(f"continuity: {activity['id']} terminal state lacks observed evidence")
        if runtime['suspended'] and not runtime['checkpoint_digest']: errors.append('continuity: suspended execution lacks checkpoint digest')
        if runtime['suspended'] and any(a['status'] == 'running' for a in runtime['activities']):
            errors.append('continuity: suspended snapshot contains a running activity')
        if (runtime['global_blockers'] or runtime['suspended']) and any(a['status'] == 'running' for a in runtime['activities']):
            errors.append('continuity: global stop contains a running activity')
        by_id = {a['id']: a for a in plan['activities']}
        for aid, activity in states.items():
            if activity['status'] in ('running','passed') and any(states.get(dep, {}).get('status') not in ('passed','waived','not_applicable') for dep in by_id.get(aid, {}).get('depends_on', [])):
                errors.append(f'continuity: {aid} advanced before its dependencies')
        blocked = {b['activity_id'] for b in runtime['local_blockers']}
        changed = True
        while changed:
            changed = False
            for a in plan['activities']:
                if a['id'] not in blocked and any(dep in blocked for dep in a['depends_on']): blocked.add(a['id']); changed = True
        if any(states.get(aid, {}).get('status') in ('running','passed') for aid in blocked):
            errors.append('continuity: local blocker descendant is active or passed')
    return errors


def validate_transition(previous, current):
    lifecycle = json.loads((ROOT/'contracts/lifecycle.json').read_text())
    return current in lifecycle['transitions'].get(previous, [])


def validate_handoff(previous, current, transfer=None, coordinator_transfer=None, mission=None):
    errors = validate('execution', previous) + validate('execution', current)
    if errors: return errors
    if previous['task']['id'] != current['task']['id']: errors.append('handoff task changed')
    if previous['quality_profile'] != current['quality_profile']: errors.append('quality profile changed during handoff')
    if not set(previous.get('required_gates', [])) <= set(current.get('required_gates', [])):
        errors.append('quality: required mission gates downgraded during handoff')
    if current['state'] == 'complete':
        if mission is None: errors.append('quality: mission contract required for completed handoff')
        else: errors += validate_execution_for_mission(mission, current)
    if not validate_transition(previous['state'], current['state']): errors.append('invalid lifecycle transition')
    old_coord, new_coord = previous['ownership']['coordinator_id'], current['ownership']['coordinator_id']
    if old_coord != new_coord:
        observed_refs = {entry['ref'] for entry in current['evidence'] if entry['status'] == 'observed'}
        grant = coordinator_transfer or {}
        if grant.get('previous_coordinator_id') != old_coord or grant.get('new_coordinator_id') != new_coord:
            errors.append('coordinator changed without separate authorization')
        elif grant.get('authorization_ref') not in observed_refs:
            errors.append('coordinator transfer authorization lacks observed evidence')
    elif coordinator_transfer is not None:
        errors.append('coordinator transfer provided without coordinator change')
    for group in ('artifacts', 'evidence'):
        old = {entry['ref'] for entry in previous[group]}
        new = {entry['ref'] for entry in current[group]}
        if not old <= new: errors.append(f'{group}: existing references lost')
    for group in ('tests', 'acceptance'):
        if not {entry['id'] for entry in previous[group]} <= {entry['id'] for entry in current[group]}:
            errors.append(f'{group}: existing checks lost')
        current_checks = {entry['id']: entry for entry in current[group]}
        for check in previous[group]:
            if check['required'] and check['id'] in current_checks and not current_checks[check['id']]['required']:
                errors.append(f'{group}: required check downgraded')
    if previous['review']['required'] and not current['review']['required']:
        errors.append('required review downgraded')
    current_evidence = {entry['ref']: entry['status'] for entry in current['evidence']}
    for entry in previous['evidence']:
        if entry['status'] == 'observed' and current_evidence.get(entry['ref']) not in ('observed', None):
            errors.append('observed evidence downgraded')
    changed = previous['ownership']['executor_id'] != current['ownership']['executor_id']
    if changed:
        if transfer is None: errors.append('executor changed without transfer')
        else:
            errors += validate('fallback', transfer)
            if not errors:
                if transfer['state'] != 'transferred' or transfer['task_id'] != current['task']['id']:
                    errors.append('transfer not completed for task')
                if transfer['previous_agent_id'] != previous['ownership']['executor_id'] or transfer['new_executor']['agent_id'] != current['ownership']['executor_id']:
                    errors.append('transfer owners do not match handoff')
                observed = {entry['ref'] for entry in current['evidence'] if entry['status'] == 'observed'}
                for key in ('previous_agent_status_ref', 'previous_release_ref', 'new_claim_ref'):
                    if transfer[key] not in observed: errors.append(f'transfer: {key} lacks observed evidence')
                artifacts = {entry['ref'] for entry in current['artifacts']}
                for key in ('checkpoint_ref', 'handoff_ref'):
                    if transfer[key] not in artifacts: errors.append(f'transfer: {key} missing from artifacts')
                if not set(transfer['evidence_refs']) <= {entry['ref'] for entry in current['evidence']}:
                    errors.append('transfer: evidence references lost')
    elif transfer is not None:
        errors.append('transfer provided without executor change')
    return errors


def validate_metrics_against_execution(metrics, execution):
    errors = validate('metrics', metrics) + validate('execution', execution)
    if errors: return errors
    if metrics['task_id'] != execution['task']['id']: errors.append('metrics task differs from execution')
    if (metrics['provider'],metrics['model'],metrics['reasoning']) != (
            execution['executor']['provider'],execution['executor']['model'],execution['executor']['reasoning']):
        errors.append('metrics executor differs from execution')
    for group in ('tests','acceptance'):
        expected = {key: 0 for key in metrics[group]}
        for check in execution[group]:
            expected[check['status']] += 1
        for key, value in metrics[group].items():
            if value is not None and value != expected[key]:
                errors.append(f'metrics: {group}.{key} differs from execution')
    if metrics['outcome'] == 'complete' and execution['state'] != 'complete':
        errors.append('metrics: completion differs from execution')
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('kind', choices=('execution', 'metrics', 'fallback', 'route', 'cost', 'handoff', 'provider'))
    parser.add_argument('file', type=Path)
    parser.add_argument('next_file', type=Path, nargs='?')
    parser.add_argument('--transfer', type=Path)
    parser.add_argument('--coordinator-transfer', type=Path)
    parser.add_argument('--execution', type=Path)
    parser.add_argument('--mission', type=Path)
    args = parser.parse_args()
    if args.kind == 'handoff':
        if args.next_file is None: parser.error('handoff requires previous and current files')
        transfer = json.loads(args.transfer.read_text()) if args.transfer else None
        grant = json.loads(args.coordinator_transfer.read_text()) if args.coordinator_transfer else None
        mission = json.loads(args.mission.read_text()) if args.mission else None
        errors = validate_handoff(json.loads(args.file.read_text()),json.loads(args.next_file.read_text()),transfer,grant,mission)
    else:
        if args.next_file or args.transfer: parser.error('extra file or transfer only valid for handoff')
        data = json.loads(args.file.read_text())
        if args.execution:
            if args.kind != 'metrics': parser.error('--execution only valid for metrics')
            errors = validate_metrics_against_execution(data,json.loads(args.execution.read_text()))
        elif args.mission:
            if args.kind != 'execution': parser.error('--mission only valid for execution')
            errors = validate_execution_for_mission(json.loads(args.mission.read_text()), data)
        else:
            errors = validate(args.kind, data)
    if errors:
        raise SystemExit('\n'.join(errors))
    scope = ' (record only; use --mission for mission gate validation)' if args.kind == 'execution' and not args.mission else ' (record validation only, not operational enforcement)' if args.kind == 'cost' else ''
    print(f'{args.kind} contract passed' + scope)


if __name__ == '__main__': main()
