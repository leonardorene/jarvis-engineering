#!/usr/bin/env python3
"""Deterministic test discovery gate (G-RM1).

Given a required-test matrix and a tests directory: collect with unittest's loader (no execution),
verify every required ID is collected, statically check each required test body contains an
assertion, flag test-like files outside the discovery pattern, then run ONLY the required tests in an
isolated subprocess and accept an ID only if it actually executed and passed.
Prints a JSON verdict on stdout; exit 0 only for PASS (1 FAIL, 2 usage error, also FAIL).

Matrix JSON: ["id", ...] or {"required": ["id", {"id": "...", "na": "justification"}, ...]}.
N/A is explicit only; an N/A entry without a non-blank justification is a FAIL.
"""
import argparse, ast, fnmatch, json, os, subprocess, sys, unittest
from pathlib import Path

ACCEPTED = 'passed'


def _reason(code, detail, test_id=None):
    r = {'code': code, 'detail': detail}
    if test_id is not None:
        r['id'] = test_id
    return r


# ---------- worker: runs in an isolated interpreter with cwd = tests dir ----------
class _Recorder(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.status = {}

    def _set(self, test, status, err=None):
        tid = test.id()
        if self.status.get(tid, {}).get('status') in ('failed', 'error') and status == 'passed':
            return
        entry = {'status': status}
        if err is not None:
            entry['detail'] = self._exc_info_to_string(err, test).strip().splitlines()[-1][:300]
        self.status[tid] = entry

    def addSuccess(self, test): self._set(test, 'passed')
    def addFailure(self, test, err): super().addFailure(test, err); self._set(test, 'failed', err)
    def addError(self, test, err): super().addError(test, err); self._set(test, 'error', err)
    def addSkip(self, test, reason): self.status[test.id()] = {'status': 'skipped', 'detail': str(reason)}
    def addExpectedFailure(self, test, err): self._set(test, 'expected_failure')
    def addUnexpectedSuccess(self, test): self._set(test, 'unexpected_success')

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._set(test, 'error' if not issubclass(err[0], test.failureException) else 'failed', err)


def _flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _flatten(t)
        else:
            yield t


def _worker(tests_dir, pattern, run_ids):
    root = Path(tests_dir).resolve()
    loader = unittest.TestLoader()
    suite = loader.discover(str(root), pattern=pattern, top_level_dir=str(root))
    tests, collection_errors, outside = {}, [], []
    for t in _flatten(suite):
        tid = t.id()
        if type(t).__module__ == 'unittest.loader' or tid.startswith('unittest.loader.'):
            collection_errors.append(tid)
            continue
        mod = sys.modules.get(type(t).__module__)
        f = getattr(mod, '__file__', None)
        if not f or not Path(f).resolve().is_relative_to(root):
            outside.append(tid)
            continue
        tests[tid] = t
    for e in loader.errors:
        collection_errors.append(str(e).strip().splitlines()[-1][:300])
    result = _Recorder()
    selected = [tests[i] for i in sorted(run_ids) if i in tests]
    if selected:
        unittest.TestSuite(selected).run(result)
    files = {tid: str(Path(sys.modules[type(t).__module__].__file__).resolve()) for tid, t in tests.items()}
    return {'collected': sorted(tests), 'collection_errors': sorted(set(collection_errors)),
            'outside_root': sorted(outside), 'results': result.status, 'files': files}


# ---------- static checks ----------
def _is_package_path(root, path):
    d = path.parent
    while d != root:
        if not (d / '__init__.py').is_file():
            return False
        d = d.parent
    return True


def scan_files(root, pattern):
    reasons = []
    for p in sorted(root.rglob('*.py')):
        if '__pycache__' in p.parts or p.name == '__init__.py':
            continue
        rel = p.relative_to(root).as_posix()
        matches = fnmatch.fnmatch(p.name, pattern)
        if not matches and 'test' in p.name.lower():
            reasons.append(_reason('outside_pattern', f'{rel}: looks like a test file but does not match {pattern!r}'))
        elif matches and not _is_package_path(root, p):
            reasons.append(_reason('outside_pattern', f'{rel}: matches {pattern!r} but sits in a non-package directory, not discoverable'))
    return reasons


def _asserts(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) \
                and n.func.value.id == 'self' and (n.func.attr.startswith('assert') or n.func.attr.startswith('fail')):
            return True
    return False


def _self_calls(node):
    return {n.func.attr for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == 'self'}


def has_assertion(source_file, class_name, method_name):
    """True/False, or None when the method source cannot be located (treated as no assertion)."""
    try:
        tree = ast.parse(Path(source_file).read_text(), filename=str(source_file))
    except (OSError, SyntaxError):
        return None
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}

    def methods(cls_name, seen=()):
        cls = classes.get(cls_name)
        if cls is None or cls_name in seen:
            return {}
        out = {}
        for b in reversed(cls.bases):
            if isinstance(b, ast.Name):
                out.update(methods(b.id, seen + (cls_name,)))
        out.update({n.name: n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))})
        return out

    table = methods(class_name)
    if method_name not in table:
        return None
    todo, visited = [method_name], set()
    while todo:
        name = todo.pop()
        if name in visited or name not in table:
            continue
        visited.add(name)
        if _asserts(table[name]):
            return True
        todo.extend(sorted(_self_calls(table[name]) - visited))
    return False


# ---------- matrix ----------
def load_matrix(matrix_path, cli_ids):
    entries = []
    if matrix_path:
        data = json.loads(Path(matrix_path).read_text())
        items = data.get('required') if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError('matrix must be a list or {"required": [...]}')
        entries.extend(items)
    entries.extend(cli_ids or [])
    required, na, reasons, seen = [], {}, [], set()
    for e in entries:
        if isinstance(e, str):
            tid, is_na, just = e, False, None
        elif isinstance(e, dict) and isinstance(e.get('id'), str):
            tid, is_na, just = e['id'], 'na' in e, e.get('na')
        else:
            raise ValueError(f'invalid matrix entry: {e!r}')
        if tid in seen:
            reasons.append(_reason('duplicate_id', 'required ID listed more than once', tid))
            continue
        seen.add(tid)
        if is_na:
            if not isinstance(just, str) or not just.strip():
                reasons.append(_reason('na_without_justification', 'N/A must carry a non-blank justification', tid))
                required.append(tid)
            else:
                na[tid] = just.strip()
        else:
            required.append(tid)
    if not seen:
        reasons.append(_reason('empty_matrix', 'required-test matrix is empty'))
    return sorted(required), na, reasons


# ---------- gate ----------
def run_gate(tests_dir, pattern, required, na, timeout):
    root = Path(tests_dir).resolve()
    reasons = scan_files(root, pattern)
    cmd = [sys.executable, '-I', '-B', str(Path(__file__).resolve()), '--_worker', str(root), pattern, json.dumps(required)]
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=timeout,
                          env={k: v for k, v in os.environ.items() if not k.startswith('PYTHON')})
    try:
        w = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        reasons.append(_reason('worker_failed', f'exit {proc.returncode}: {proc.stderr.strip()[-300:]}'))
        w = {'collected': [], 'collection_errors': [], 'outside_root': [], 'results': {}, 'files': {}}
    if not w['collected']:
        reasons.append(_reason('zero_collected', 'no tests collected'))
    for e in w['collection_errors']:
        reasons.append(_reason('collection_error', e))
    for tid in w['outside_root']:
        reasons.append(_reason('outside_tests_dir', 'test module resolved outside the tests directory', tid))
    collected = set(w['collected'])
    per = {}
    for tid in required:
        if tid not in collected:
            prefix = tid + '.'
            hint = 'ID names a class/module, not a test method' if any(c.startswith(prefix) for c in collected) else 'not collected'
            per[tid] = {'status': 'absent', 'detail': hint}
            reasons.append(_reason('required_absent', hint, tid))
            continue
        res = w['results'].get(tid, {'status': 'not_run'})
        mod, cls, meth = tid.rsplit('.', 2)
        assertion = has_assertion(w['files'][tid], cls, meth)
        per[tid] = dict(res, has_assertion=bool(assertion))
        if not assertion:
            reasons.append(_reason('no_assertion', 'test body has no self.assert*/self.fail* (directly or via self helpers)'
                                   if assertion is False else 'test method source not found for assertion check', tid))
        if res['status'] != ACCEPTED:
            reasons.append(_reason('required_not_passed', res['status'], tid))
    for tid, just in na.items():
        per[tid] = {'status': 'n/a', 'justification': just}
    return per, w['collected'], reasons


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == '--_worker':
        print(json.dumps(_worker(argv[1], argv[2], json.loads(argv[3])), sort_keys=True))
        return 0
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--tests-dir', required=True)
    ap.add_argument('--matrix', help='JSON matrix file')
    ap.add_argument('--id', action='append', default=[], help='required test ID (repeatable)')
    ap.add_argument('--pattern', default='test*.py')
    ap.add_argument('--timeout', type=float, default=600)
    a = ap.parse_args(argv)
    out = {'verdict': 'FAIL', 'tests_dir': str(Path(a.tests_dir).resolve()), 'pattern': a.pattern,
           'tests': {}, 'collected': [], 'reasons': []}
    try:
        if not Path(a.tests_dir).is_dir():
            raise ValueError(f'tests dir not found: {a.tests_dir}')
        required, na, reasons = load_matrix(a.matrix, a.id)
        per, collected, gate_reasons = run_gate(a.tests_dir, a.pattern, required, na, a.timeout)
    except (ValueError, OSError, subprocess.TimeoutExpired) as e:
        out['reasons'] = [_reason('usage', str(e))]
        print(json.dumps(out, indent=2, sort_keys=True))
        return 2
    out['tests'] = dict(sorted(per.items()))
    out['collected'] = collected
    out['reasons'] = sorted(reasons + gate_reasons, key=lambda r: (r['code'], r.get('id', ''), r['detail']))
    out['verdict'] = 'FAIL' if out['reasons'] else 'PASS'
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0 if out['verdict'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
