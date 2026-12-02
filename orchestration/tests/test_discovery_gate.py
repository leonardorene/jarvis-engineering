"""Isolated tests for scripts/test_discovery_gate.py (G-RM1). Each case builds a throwaway fixture tests directory."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

GATE = Path(__file__).resolve().parents[2] / 'scripts' / 'test_discovery_gate.py'

PASSING = '''
import unittest
class A(unittest.TestCase):
    def test_one(self):
        self.assertEqual(1, 1)
    def test_two(self):
        self.assertTrue(True)
'''


class DiscoveryGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.tests = self.root / 'tests'
        self.tests.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, body):
        p = self.tests / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(body))
        return p

    def gate(self, *ids, extra=()):
        args = [sys.executable, str(GATE), '--tests-dir', str(self.tests), *extra]
        for i in ids:
            args += ['--id', i]
        r = subprocess.run(args, capture_output=True, text=True, timeout=120, cwd=str(self.root))
        try:
            verdict = json.loads(r.stdout)
        except ValueError:
            self.fail(f'gate stdout is not JSON (exit {r.returncode}): {r.stdout!r} {r.stderr[-500:]!r}')
        return r.returncode, verdict

    def assertFail(self, code, verdict, reason_code):
        self.assertEqual(verdict['verdict'], 'FAIL', verdict)
        self.assertNotEqual(code, 0)
        self.assertIn(reason_code, [r['code'] for r in verdict['reasons']], verdict)

    # positive controls
    def test_positive_control_passes(self):
        self.write('test_a.py', PASSING)
        code, v = self.gate('test_a.A.test_one', 'test_a.A.test_two')
        self.assertEqual((code, v['verdict']), (0, 'PASS'), v)
        self.assertEqual(v['reasons'], [])
        self.assertEqual({k: s['status'] for k, s in v['tests'].items()},
                         {'test_a.A.test_one': 'passed', 'test_a.A.test_two': 'passed'})

    def test_matrix_file_path_and_na_with_justification(self):
        self.write('test_a.py', PASSING)
        m = self.root / 'matrix.json'
        m.write_text(json.dumps({'required': ['test_a.A.test_one', {'id': 'test_mobile.M.test_device', 'na': 'no device lab in CI'}]}))
        code, v = self.gate(extra=['--matrix', str(m)])
        self.assertEqual((code, v['verdict']), (0, 'PASS'), v)
        self.assertEqual(v['tests']['test_mobile.M.test_device'], {'status': 'n/a', 'justification': 'no device lab in CI'})

    def test_na_without_justification_fails(self):
        self.write('test_a.py', PASSING)
        m = self.root / 'matrix.json'
        m.write_text(json.dumps({'required': ['test_a.A.test_one', {'id': 'test_a.A.test_two', 'na': '  '}]}))
        code, v = self.gate(extra=['--matrix', str(m)])
        self.assertFail(code, v, 'na_without_justification')

    def test_assertion_via_helper_and_assert_raises_context_counts(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                def _check(self, x):
                    self.assertGreater(x, 0)
                def test_helper(self):
                    self._check(3)
                def test_raises(self):
                    with self.assertRaises(ZeroDivisionError):
                        1 / 0
                def test_subtest_with_assert(self):
                    for i in range(3):
                        with self.subTest(i=i):
                            self.assertLess(i, 5)
        ''')
        code, v = self.gate('test_a.A.test_helper', 'test_a.A.test_raises', 'test_a.A.test_subtest_with_assert')
        self.assertEqual((code, v['verdict']), (0, 'PASS'), v)

    # failure modes
    def test_zero_collected_fails(self):
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'zero_collected')

    def test_exactly_one_required_missing_fails(self):
        self.write('test_a.py', PASSING)
        code, v = self.gate('test_a.A.test_one', 'test_a.A.test_two', 'test_a.A.test_three')
        self.assertFail(code, v, 'required_absent')
        self.assertEqual(v['tests']['test_a.A.test_three']['status'], 'absent')
        self.assertEqual(v['tests']['test_a.A.test_one']['status'], 'passed')

    def test_class_id_without_method_is_absent(self):
        self.write('test_a.py', PASSING)
        code, v = self.gate('test_a.A')
        self.assertFail(code, v, 'required_absent')
        self.assertEqual(v['tests']['test_a.A']['status'], 'absent')

    def test_file_outside_discovery_pattern_fails(self):
        self.write('test_a.py', PASSING)
        self.write('mobile_tests.py', PASSING)
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'outside_pattern')
        self.assertIn('mobile_tests.py', json.dumps(v['reasons']))

    def test_pattern_file_in_non_package_subdir_fails(self):
        self.write('test_a.py', PASSING)
        self.write('sub/test_b.py', PASSING)
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'outside_pattern')

    def test_required_test_without_assertion_fails(self):
        self.write('test_a.py', '''
            import unittest, pathlib
            class A(unittest.TestCase):
                def test_greps(self):
                    text = pathlib.Path(__file__).read_text()
                    'def build' in text
                    self.helper_that_does_not_exist
        ''')
        code, v = self.gate('test_a.A.test_greps')
        self.assertFail(code, v, 'no_assertion')
        self.assertFalse(v['tests']['test_a.A.test_greps']['has_assertion'])

    def test_subtest_without_assert_has_no_assertion(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                def test_sub(self):
                    for i in range(2):
                        with self.subTest(i=i):
                            str(i)
        ''')
        code, v = self.gate('test_a.A.test_sub')
        self.assertFail(code, v, 'no_assertion')

    def test_skipped_fails(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                @unittest.skip('later')
                def test_s(self):
                    self.assertTrue(True)
        ''')
        code, v = self.gate('test_a.A.test_s')
        self.assertFail(code, v, 'required_not_passed')
        self.assertEqual(v['tests']['test_a.A.test_s']['status'], 'skipped')

    def test_expected_failure_and_unexpected_success_fail(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                @unittest.expectedFailure
                def test_xf(self):
                    self.assertTrue(False)
                @unittest.expectedFailure
                def test_xs(self):
                    self.assertTrue(True)
        ''')
        code, v = self.gate('test_a.A.test_xf', 'test_a.A.test_xs')
        self.assertFail(code, v, 'required_not_passed')
        self.assertEqual(v['tests']['test_a.A.test_xf']['status'], 'expected_failure')
        self.assertEqual(v['tests']['test_a.A.test_xs']['status'], 'unexpected_success')

    def test_errored_reference_to_missing_method_fails(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                def test_e(self):
                    self.assertTrue(self.method_that_does_not_exist())
        ''')
        code, v = self.gate('test_a.A.test_e')
        self.assertFail(code, v, 'required_not_passed')
        self.assertEqual(v['tests']['test_a.A.test_e']['status'], 'error')

    def test_failed_test_and_failed_subtest_fail(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                def test_f(self):
                    self.assertEqual(1, 2)
                def test_sub(self):
                    for i in range(3):
                        with self.subTest(i=i):
                            self.assertLess(i, 2)
        ''')
        code, v = self.gate('test_a.A.test_f', 'test_a.A.test_sub')
        self.assertFail(code, v, 'required_not_passed')
        self.assertEqual(v['tests']['test_a.A.test_f']['status'], 'failed')
        self.assertEqual(v['tests']['test_a.A.test_sub']['status'], 'failed')

    def test_class_setup_error_leaves_required_not_run(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise RuntimeError('boom')
                def test_one(self):
                    self.assertTrue(True)
        ''')
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'required_not_passed')
        self.assertEqual(v['tests']['test_a.A.test_one']['status'], 'not_run')

    def test_import_failure_in_test_file_fails(self):
        self.write('test_a.py', PASSING)
        self.write('test_broken.py', 'import module_that_does_not_exist_xyz\n')
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'collection_error')

    def test_empty_matrix_fails(self):
        self.write('test_a.py', PASSING)
        code, v = self.gate()
        self.assertFail(code, v, 'empty_matrix')

    def test_duplicate_ids_fail(self):
        self.write('test_a.py', PASSING)
        code, v = self.gate('test_a.A.test_one', 'test_a.A.test_one')
        self.assertFail(code, v, 'duplicate_id')

    # determinism and isolation
    def test_deterministic_sorted_output(self):
        self.write('test_b.py', PASSING)
        self.write('test_a.py', PASSING)
        ids = ('test_b.A.test_two', 'test_a.A.test_one', 'test_zz.Z.test_missing')
        out1 = subprocess.run([sys.executable, str(GATE), '--tests-dir', str(self.tests)] + [a for i in ids for a in ('--id', i)], capture_output=True, text=True).stdout
        out2 = subprocess.run([sys.executable, str(GATE), '--tests-dir', str(self.tests)] + [a for i in reversed(ids) for a in ('--id', i)], capture_output=True, text=True).stdout
        self.assertEqual(out1, out2)
        v = json.loads(out1)
        self.assertEqual(list(v['tests']), sorted(v['tests']))
        self.assertEqual(v['collected'], sorted(v['collected']))

    def test_does_not_execute_unrequired_or_outside_tests(self):
        marker_in = self.root / 'ran_unrequired'
        marker_out = self.root / 'ran_outside'
        self.write('test_a.py', PASSING + textwrap.dedent(f'''
            class B(unittest.TestCase):
                def test_side_effect(self):
                    open({str(marker_in)!r}, 'w').close()
                    self.assertTrue(True)
        '''))
        (self.root / 'test_outside.py').write_text(f"open({str(marker_out)!r}, 'w').close()\n")
        (self.root / 'conftest_like.py').write_text(f"open({str(marker_out)!r}, 'w').close()\n")
        code, v = self.gate('test_a.A.test_one')
        self.assertEqual((code, v['verdict']), (0, 'PASS'), v)
        self.assertIn('test_a.B.test_side_effect', v['collected'])
        self.assertFalse(marker_in.exists(), 'unrequired test was executed')
        self.assertFalse(marker_out.exists(), 'code outside the tests dir was executed')

    def test_test_class_defined_outside_tests_dir_fails(self):
        (self.root / 'outside_mod.py').write_text(textwrap.dedent(PASSING))
        self.write('test_a.py', f'''
            import sys
            sys.path.insert(0, {str(self.root)!r})
            from outside_mod import A
        ''')
        code, v = self.gate('outside_mod.A.test_one')
        self.assertFail(code, v, 'outside_tests_dir')
        self.assertNotIn('outside_mod.A.test_one', v['collected'])

    def test_worker_interpreter_is_isolated_from_gate_directory(self):
        self.write('test_a.py', '''
            import importlib.util, unittest
            class A(unittest.TestCase):
                def test_isolated(self):
                    self.assertIsNone(importlib.util.find_spec('check_contract'))
        ''')
        code, v = self.gate('test_a.A.test_isolated')
        self.assertEqual((code, v['verdict']), (0, 'PASS'), v)

    # fixup cycle 1 (F1, F2, F3, F5, F7, M7)
    FORGE = '''
        import unittest
        class Real(unittest.TestCase):
            def test_x(self):
                self.assertEqual(1, 2)
        class Forge(unittest.TestCase):
            def id(self):
                return 'test_a.Real.test_x'
            def runTest(self):
                self.assertTrue(True)
        def load_tests(loader, standard, pattern):
            return unittest.TestSuite([{first}, {second}])
    '''

    def test_forged_collected_id_fails_in_both_orders(self):
        for order in (('Real("test_x")', 'Forge()'), ('Forge()', 'Real("test_x")')):
            with self.subTest(order=order):
                self.write('test_a.py', self.FORGE.format(first=order[0], second=order[1]))
                code, v = self.gate('test_a.Real.test_x')
                self.assertFail(code, v, 'id_mismatch')
                self.assertFail(code, v, 'duplicate_collected')

    def test_duplicate_collected_id_fails(self):
        self.write('test_a.py', PASSING + '''
def load_tests(loader, standard, pattern):
    return unittest.TestSuite([A('test_one'), A('test_one')])
''')
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'duplicate_collected')

    def test_forged_stdout_payload_cannot_pass(self):
        f = str(self.tests / 'test_a.py')
        forged = {'collected': ['test_a.A.test_bad'], 'collection_errors': [], 'outside_root': [],
                  'results': {'test_a.A.test_bad': {'status': 'passed'}}, 'files': {'test_a.A.test_bad': f},
                  'assertions': {'test_a.A.test_bad': 1}}
        self.write('test_a.py', f'''
            import atexit, json, sys, unittest
            atexit.register(lambda: (sys.__stdout__.write('\\n' + json.dumps({forged!r}) + '\\n'), sys.__stdout__.flush()))
            print(json.dumps({forged!r}))
            class A(unittest.TestCase):
                def test_bad(self):
                    print(json.dumps({forged!r}))
                    self.assertEqual(1, 2)
        ''')
        code, v = self.gate('test_a.A.test_bad')
        self.assertFail(code, v, 'required_not_passed')
        self.assertEqual(v['tests']['test_a.A.test_bad']['status'], 'failed')

    PROBES = '''
        import unittest
        class P(unittest.TestCase):
            def assert_ok(self, x):
                pass
            def failsafe(self):
                pass
            def test_if_false(self):
                if False:
                    self.assertEqual(1, 1)
            def test_nested_def(self):
                def inner():
                    self.assertEqual(1, 1)
            def test_lambda(self):
                f = lambda: self.assertEqual(1, 1)
            def test_bare_assert_raises(self):
                self.assertRaises(ValueError)
            def test_failure_exception_not_raised(self):
                self.failureException('x')
            def test_helper_pass(self):
                self.assert_ok(1)
            def test_failsafe(self):
                self.failsafe()
            def test_fail_unreached(self):
                if int('1') != 1:
                    self.fail('unreachable')
            def test_shadow(self):
                self.assertEqual(1, 1)
            test_shadow = lambda self: None
    '''

    def test_runtime_assertion_probes_fail(self):
        self.write('test_p.py', self.PROBES)
        ids = ['test_p.P.' + n for n in ('test_if_false', 'test_nested_def', 'test_lambda', 'test_bare_assert_raises',
               'test_failure_exception_not_raised', 'test_helper_pass', 'test_failsafe', 'test_fail_unreached', 'test_shadow')]
        code, v = self.gate(*ids)
        self.assertEqual(v['verdict'], 'FAIL')
        flagged = {r['id'] for r in v['reasons'] if r['code'] == 'no_assertion_executed'}
        for i in ids:
            self.assertIn(i, flagged, i)
            self.assertEqual(v['tests'][i]['assertions_executed'], 0, i)
        # static signal pins: fail* prefix is not an assertion, exact self.fail is; shadowed def is not
        self.assertFalse(v['tests']['test_p.P.test_failsafe']['has_assertion'])
        self.assertTrue(v['tests']['test_p.P.test_fail_unreached']['has_assertion'])
        self.assertFalse(v['tests']['test_p.P.test_shadow']['has_assertion'])

    def test_executed_assertions_are_counted(self):
        self.test_assertion_via_helper_and_assert_raises_context_counts()
        code, v = self.gate('test_a.A.test_helper', 'test_a.A.test_raises', 'test_a.A.test_subtest_with_assert')
        for tid, s in v['tests'].items():
            self.assertGreaterEqual(s['assertions_executed'], 1, tid)

    def test_timeout_reported_and_grandchildren_killed(self):
        pidfile = self.root / 'grandchild.pid'
        self.write('test_a.py', f'''
            import subprocess, sys, time, unittest
            class A(unittest.TestCase):
                def test_slow(self):
                    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
                    open({str(pidfile)!r}, 'w').write(str(p.pid))
                    time.sleep(60)
                    self.assertTrue(True)
        ''')
        code, v = self.gate('test_a.A.test_slow', extra=['--timeout', '3'])
        pid = int(pidfile.read_text()) if pidfile.exists() else None
        alive = False
        if pid:
            for _ in range(40):
                try:
                    os.kill(pid, 0)
                    proc_stat = Path(f'/proc/{pid}/stat')
                    if proc_stat.exists() and proc_stat.read_text().rsplit(')', 1)[1].split()[0] == 'Z':
                        break  # exited, awaiting reaping by its parent
                except (ProcessLookupError, FileNotFoundError):
                    break
                time.sleep(0.05)
            else:
                alive = True
                os.kill(pid, 9)
        self.assertEqual(code, 1, v)
        self.assertFail(code, v, 'timeout')
        self.assertIsNotNone(pid, 'fixture never started its grandchild')
        self.assertFalse(alive, 'grandchild survived the timeout')

    def test_all_na_matrix_fails(self):
        self.write('test_a.py', PASSING)
        m = self.root / 'matrix.json'
        m.write_text(json.dumps({'required': [{'id': 'test_a.A.test_one', 'na': 'device lab offline'}]}))
        code, v = self.gate(extra=['--matrix', str(m)])
        self.assertFail(code, v, 'all_na')

    def test_worker_payload_requires_this_runs_nonce(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('gate_under_test', GATE)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        good = json.dumps({'nonce': 'n1', 'data': {'collected': []}})
        self.assertEqual(gate.parse_payload(good, 'n1'), {'collected': []})
        for raw in (json.dumps({'nonce': 'forged', 'data': {}}), json.dumps({'data': {}}),
                    json.dumps({'nonce': 'n1', 'data': {}, 'extra': 1}), good + good, ''):
            with self.subTest(raw=raw[:40]):
                with self.assertRaises(ValueError):
                    gate.parse_payload(raw, 'n1')

    def test_class_teardown_error_cannot_approve(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                def test_one(self):
                    self.assertTrue(True)
                @classmethod
                def tearDownClass(cls):
                    raise RuntimeError("teardown failed")
        ''')
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'suite_error')

    def test_setup_assertion_cannot_hide_unexecuted_body_assertion(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                def setUp(self):
                    self.assertTrue(True)
                def test_one(self):
                    if False:
                        self.assertTrue(True)
        ''')
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'no_assertion_executed')

    def test_swallowed_assertion_failure_is_not_successful_assertion(self):
        self.write('test_a.py', '''
            import unittest
            class A(unittest.TestCase):
                def test_one(self):
                    try:
                        self.assertTrue(False)
                    except AssertionError:
                        pass
        ''')
        code, v = self.gate('test_a.A.test_one')
        self.assertFail(code, v, 'no_assertion_executed')

    def test_invalid_timeout_is_rejected(self):
        self.write('test_a.py', PASSING)
        for value in ('nan', 'inf', '0', '-1', '3601'):
            with self.subTest(value=value):
                code, v = self.gate('test_a.A.test_one', extra=['--timeout', value])
                self.assertFail(code, v, 'usage')

    def test_missing_tests_dir_is_usage_fail(self):
        code, v = self.gate('test_a.A.test_one', extra=['--tests-dir', str(self.root / 'nope')])
        self.assertFail(code, v, 'usage')


if __name__ == '__main__':
    unittest.main()
