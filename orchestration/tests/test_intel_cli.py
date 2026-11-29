import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, 'jarvis_intel.py')
FX = os.path.join(ROOT, 'intel', 'fixtures')
NOW = '2026-11-29T19:20:00Z'


def run(*args):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True)


class CliTests(unittest.TestCase):
    def snapshot(self):
        r = run('snapshot', '--linear', os.path.join(FX, 'backlog.json'),
                '--executions', os.path.join(FX, 'executions.json'))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def analyze(self, snap, *extra):
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
            f.write(snap)
        try:
            return run('analyze', f.name, '--now', NOW, *extra)
        finally:
            os.unlink(f.name)

    def test_snapshot_is_deterministic_json(self):
        a = self.snapshot()
        self.assertEqual(a, self.snapshot())
        self.assertIn('issues', json.loads(a))

    def test_analyze_json_is_read_only_and_deterministic(self):
        snap = self.snapshot()
        a = self.analyze(snap, '--context', os.path.join(FX, 'context.json'))
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(a.stdout, self.analyze(snap, '--context', os.path.join(FX, 'context.json')).stdout)
        self.assertIn('"external_changes": "none"', a.stdout)

    def test_analyze_text_format(self):
        r = self.analyze(self.snapshot(), '--format', 'text')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('external changes: none', r.stdout)

    def test_missing_context_never_yields_ready(self):
        r = self.analyze(self.snapshot(), '--format', 'text')
        self.assertIn('readiness:', r.stdout)
        self.assertNotIn('ready=', r.stdout)

    def test_unknown_subcommand_and_missing_file_fail(self):
        self.assertNotEqual(run('deploy').returncode, 0)
        self.assertNotEqual(run('analyze', '/nonexistent.json').returncode, 0)


if __name__ == '__main__':
    unittest.main()
