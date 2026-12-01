"""No test module may leave the shared provider policy different from the shipped contract (F-E). Each module that touches POLICY is
run alone in a subprocess, which then compares the in-memory policy with contracts/provider-policy.json."""
import json
import subprocess
import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parents[1]
PROBE = r'''
import json, sys, unittest
sys.path.insert(0, 'tests'); sys.path.insert(0, '.')
import providers
name = sys.argv[1]
unittest.TextTestRunner(stream=open('/dev/null', 'w')).run(unittest.defaultTestLoader.loadTestsFromName(name))
shipped = json.loads(open('contracts/provider-policy.json').read())
print(json.dumps({k: providers.POLICY.get(k) for k in shipped if providers.POLICY.get(k) != shipped[k]}, default=str))
'''


class PolicyHygiene(unittest.TestCase):
    def test_no_module_leaks_policy_mutations(self):
        mods = sorted(p.stem for p in (HERE / 'tests').glob('test_*.py') if 'POLICY[' in p.read_text() and p.stem != 'test_policy_hygiene')
        self.assertIn('test_provider_identity', mods)
        for mod in mods:
            out = subprocess.run([sys.executable, '-c', PROBE, mod], cwd=HERE, capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr[-500:])
            self.assertEqual(json.loads(out.stdout.strip().splitlines()[-1]), {}, mod)


if __name__ == '__main__': unittest.main()
