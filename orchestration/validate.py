#!/usr/bin/env python3
"""Offline validator for Jarvis's restricted JSON Schema vocabulary and gates."""
import argparse
from datetime import datetime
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


def validate(kind, data):
    schema = json.loads((ROOT/'contracts'/f'{kind}.schema.json').read_text())
    errors = _check(data, schema, schema.get('$defs', {}))
    if errors: return errors
    if kind == 'fallback':
        if data['attempt'] > data['max_attempts']: errors.append('fallback attempt limit exceeded')
        if data['previous_agent_id'] == data['new_executor']['agent_id']: errors.append('fallback executor unchanged')
        if data['state'] == 'transferred' and not (data['previous_agent_stopped'] and data['new_owner_claim_verified']):
            errors.append('transfer requires stopped previous executor and verified new owner')
    if kind == 'execution':
        if data['ownership']['executor_id'] != data['executor']['agent_id']:
            errors.append('ownership executor differs from executor agent')
        refs = {item['ref']: item['status'] for item in data['evidence']}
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
            for group in ('tests', 'acceptance'):
                if any(c['required'] and c['status'] not in ('passed', 'waived', 'not_applicable') for c in data[group]):
                    errors.append(f'{group}: required check remains open')
            if review['required'] and review['status'] not in ('passed', 'waived'):
                errors.append('review: required review remains open')
            if data['blockers']: errors.append('complete task has blockers')
        if data['state'] == 'blocked' and not data['blockers']: errors.append('blocked task needs a blocker')
    return errors


def validate_transition(previous, current):
    lifecycle = json.loads((ROOT/'contracts/lifecycle.json').read_text())
    return current in lifecycle['transitions'].get(previous, [])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('kind', choices=('execution', 'metrics', 'fallback'))
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    errors = validate(args.kind, json.loads(args.file.read_text()))
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'{args.kind} contract passed')


if __name__ == '__main__': main()
