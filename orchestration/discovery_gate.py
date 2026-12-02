#!/usr/bin/env python3
"""Deterministic test discovery gate (G-RM1).

Given a required-test matrix and a tests directory: collect with unittest's loader (no execution),
verify every required ID is collected, statically check each required test body contains an
assertion, flag test-like files outside the discovery pattern, then run ONLY the required tests in an
isolated subprocess and accept an ID only if it actually executed and passed.
Prints a JSON verdict on stdout; exit 0 only for PASS (1 FAIL, 2 usage error, also FAIL).

Matrix JSON: ["id", ...] or {"required": ["id", {"id": "...", "na": "justification"}, ...]}.
N/A is explicit only; an N/A entry without a non-blank justification is a FAIL, and an all-N/A matrix
is a FAIL.

Assertions: a required test must execute >= 1 real unittest assertion at runtime (TestCase.assert*/fail,
counted by wrapping the TestCase methods; assertRaises/Warns/Logs count only when their context exits
successfully). The static AST check is a secondary, fail-closed signal: it only resolves self helpers and
base classes in the same file, so a test whose assertions live in a helper or base class from another
module is reported no_assertion (false FAIL, by design). Accepted limit: assertTrue(True) and other
constant assertions count as executed; setup and teardown assertions do not count toward the test body.
This is a trusted-code test runner, not a sandbox or an anti-forgery boundary for malicious Python.
Discovery imports modules and can execute import-time code; use only reviewed isolated fixtures.

Worker channel: the worker writes its result once, after the run, to an inherited fd of a private temp
file, tagged with a parent-generated nonce, then os._exit()s (no atexit); test stdout/stderr go to
/dev/null. Payloads without the nonce or with extra content are rejected (worker_channel).
"""
import argparse, ast, fnmatch, functools, json, math, os, secrets, signal, subprocess, sys, tempfile, unittest
from pathlib import Path

ACCEPTED = 'passed'


def _reason(code, detail, test_id=None):
    r = {'code': code, 'detail': detail}
    if test_id is not None:
        r['id'] = test_id
    return r


# ---------- worker: runs in an isolated interpreter with cwd = tests dir ----------
_CURRENT = [None]
_COUNTS = {}
_CTX_METHODS = {'assertRaises', 'assertRaisesRegex', 'assertWarns', 'assertWarnsRegex', 'assertLogs', 'assertNoLogs'}


def _bump():
    if _CURRENT[0] is not None:
        _COUNTS[_CURRENT[0]] = _COUNTS.get(_CURRENT[0], 0) + 1


def _install_assertion_counters():
    def wrap(orig):
        @functools.wraps(orig)
        def counted(*a, **k):
            result = orig(*a, **k)
            _bump()
            return result
        return counted
    for name, attr in list(vars(unittest.TestCase).items()):
        if (name.startswith('assert') or name == 'fail') and callable(attr) and name not in _CTX_METHODS:
            setattr(unittest.TestCase, name, wrap(attr))
    original_call = unittest.TestCase._callTestMethod
    @functools.wraps(original_call)
    def call_test(self, method):
        prior = _CURRENT[0]
        _CURRENT[0] = self.id()
        try:
            return original_call(self, method)
        finally:
            _CURRENT[0] = prior
    unittest.TestCase._callTestMethod = call_test
    import unittest.case as uc
    contexts = [uc._AssertRaisesContext, uc._AssertWarnsContext]
    try:
        from unittest._log import _AssertLogsContext
        contexts.append(_AssertLogsContext)
    except ImportError:
        pass

    def wrap_exit(orig):
        @functools.wraps(orig)
        def exit_(self, *a):
            r = orig(self, *a)
            _bump()
            return r
        return exit_
    for c in contexts:
        c.__exit__ = wrap_exit(c.__exit__)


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
    _install_assertion_counters()
    loader = unittest.TestLoader()
    suite = loader.discover(str(root), pattern=pattern, top_level_dir=str(root))
    tests, collection_errors, outside, mismatch, seen, dups = {}, [], [], [], {}, set()
    for t in _flatten(suite):
        tid = t.id()
        if type(t).__module__ == 'unittest.loader' or tid.startswith('unittest.loader.'):
            collection_errors.append(tid)
            continue
        seen[tid] = seen.get(tid, 0) + 1
        if seen[tid] > 1:
            dups.add(tid)
        expected = f"{type(t).__module__}.{type(t).__qualname__}.{getattr(t, '_testMethodName', '')}"
        if expected != tid:
            mismatch.append(f'{tid} (actual {expected})')
            continue
        mod = sys.modules.get(type(t).__module__)
        f = getattr(mod, '__file__', None)
        if not f or not Path(f).resolve().is_relative_to(root):
            outside.append(tid)
            continue
        tests[tid] = t
    for tid in dups:
        tests.pop(tid, None)
    for e in loader.errors:
        collection_errors.append(str(e).strip().splitlines()[-1][:300])
    result = _Recorder()
    selected = [tests[i] for i in sorted(run_ids) if i in tests]
    if selected:
        unittest.TestSuite(selected).run(result)
    files = {tid: str(Path(sys.modules[type(t).__module__].__file__).resolve()) for tid, t in tests.items()}
    # Class/module teardown failures may have a synthetic ID, while all required
    # test methods individually passed. Such failures still close the gate.
    suite_errors = sorted(tid for tid, entry in result.status.items() if tid not in run_ids
                          and entry['status'] != 'passed')
    return {'suite_errors': suite_errors, 'collected': sorted(tests), 'collection_errors': sorted(set(collection_errors)),
            'outside_root': sorted(outside), 'results': result.status, 'files': files,
            'id_mismatch': sorted(mismatch), 'duplicate_collected': sorted(dups),
            'assertions': {tid: _COUNTS.get(tid, 0) for tid in run_ids}}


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
                and n.func.value.id == 'self' and (n.func.attr.startswith('assert') or n.func.attr == 'fail'):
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
        for n in cls.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out[n.name] = n
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                for tgt in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    if isinstance(tgt, ast.Name):
                        out[tgt.id] = n.value if n.value is not None else n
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
    elif not required:
        reasons.append(_reason('all_na', 'every matrix entry is N/A; nothing is required'))
    return sorted(required), na, reasons


# ---------- gate ----------
def parse_payload(raw, nonce):
    """Return the worker data only if raw is exactly one {'nonce','data'} object carrying this run's nonce."""
    payload = json.loads(raw)
    if not isinstance(payload, dict) or set(payload) != {'nonce', 'data'} or payload['nonce'] != nonce \
            or not isinstance(payload['data'], dict):
        raise ValueError('worker payload missing, extra keys, or nonce mismatch')
    return payload['data']


def run_gate(tests_dir, pattern, required, na, timeout):
    root = Path(tests_dir).resolve()
    reasons = scan_files(root, pattern)
    empty = {'suite_errors': [], 'collected': [], 'collection_errors': [], 'outside_root': [], 'results': {}, 'files': {},
             'id_mismatch': [], 'duplicate_collected': [], 'assertions': {}}
    nonce = secrets.token_hex(16)
    with tempfile.TemporaryFile() as chan:
        fd = chan.fileno()
        cmd = [sys.executable, '-I', '-B', str(Path(__file__).resolve()), '--_worker']
        proc = subprocess.Popen(cmd, cwd=str(root), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, pass_fds=(fd,), start_new_session=True,
                                env={k: v for k, v in os.environ.items() if k in ('PATH', 'LANG', 'LC_ALL', 'TZ', 'TMPDIR')})
        spec = json.dumps({'fd': fd, 'nonce': nonce, 'root': str(root), 'pattern': pattern, 'run': required})
        try:
            _, err = proc.communicate(spec.encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            reasons.append(_reason('timeout', f'worker exceeded {timeout}s; process group killed'))
            return {tid: {'status': 'not_run'} for tid in required}, [], reasons
        finally:
            _kill_group(proc)
        chan.seek(0)
        raw = chan.read().decode('utf-8', 'replace')
    try:
        if proc.returncode != 0:
            raise ValueError('worker did not finish successfully')
        w = parse_payload(raw, nonce)
        if set(w) != set(empty):
            raise ValueError('worker result fields incomplete or unexpected')
        if any(type(w[key]) is not type(value) for key, value in empty.items()):
            raise ValueError('worker result types invalid')
    except (ValueError, TypeError):
        reasons.append(_reason('worker_channel', f'invalid or tampered worker payload; exit {proc.returncode}: '
                               f'{err.decode("utf-8", "replace").strip()[-300:]}'))
        w = empty
    for tid in w['suite_errors']:
        reasons.append(_reason('suite_error', 'suite-level setup or teardown failed', tid))
    for tid in w['id_mismatch']:
        reasons.append(_reason('id_mismatch', 'test id() does not match module.class.method', tid.split(' ')[0]))
    for tid in w['duplicate_collected']:
        reasons.append(_reason('duplicate_collected', 'collected test ID appears more than once', tid))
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
        executed = int(w['assertions'].get(tid, 0))
        per[tid] = dict(res, has_assertion=bool(assertion), assertions_executed=executed)
        if res['status'] == ACCEPTED and executed < 1:
            reasons.append(_reason('no_assertion_executed', 'test passed without executing any unittest assertion', tid))
        if not assertion:
            reasons.append(_reason('no_assertion', 'test body has no self.assert*/self.fail* (directly or via self helpers)'
                                   if assertion is False else 'test method source not found for assertion check', tid))
        if res['status'] != ACCEPTED:
            reasons.append(_reason('required_not_passed', res['status'], tid))
    for tid, just in na.items():
        per[tid] = {'status': 'n/a', 'justification': just}
    return per, w['collected'], reasons


def _kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _worker_main():
    spec = json.loads(sys.stdin.read())
    fd, nonce = spec.pop('fd'), spec.pop('nonce')
    devnull = os.open(os.devnull, os.O_RDWR)
    for target in (0, 1, 2):
        os.dup2(devnull, target)
    sys.stdin = sys.stdout = sys.stderr = open(os.devnull, 'w')
    try:
        data = _worker(spec['root'], spec['pattern'], spec['run'])
    except BaseException:
        os._exit(3)
    blob = json.dumps({'nonce': nonce, 'data': data}, sort_keys=True).encode()
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    os.write(fd, blob)
    os._exit(0)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == '--_worker':
        _worker_main()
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
        if not math.isfinite(a.timeout) or a.timeout <= 0 or a.timeout > 3600:
            raise ValueError('timeout must be finite and within 0..3600 seconds')
        if not Path(a.tests_dir).is_dir():
            raise ValueError(f'tests dir not found: {a.tests_dir}')
        required, na, reasons = load_matrix(a.matrix, a.id)
        per, collected, gate_reasons = run_gate(a.tests_dir, a.pattern, required, na, a.timeout)
    except (ValueError, OSError, TypeError, KeyError, AttributeError, subprocess.TimeoutExpired) as e:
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
