import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recovery_policy import assess, RECOVERABLE, SECURITY

ROOT = Path(__file__).resolve().parents[1]


def observation(**changes):
    return dict({"kind": "wrong_cwd", "failure_id": "f1",
                 "security_violation": False, "effect": "not_started",
                 "process_state": "not_started", "proof_ref": "proof:original",
                 "repair_ref": "proof:corrected", "cause_corrected": True,
                 "circuit_open": False, "retries_used": 0}, **changes)


class RecoveryPolicyTests(unittest.TestCase):
    def assert_decision(self, expected, **changes):
        result = assess(observation(**changes))
        self.assertEqual(result["decision"], expected, result)
        self.assertIs(result["authorizes_execution"], False)
        return result

    def test_wrong_cwd_can_be_recovery_candidate_not_authority(self):
        result = self.assert_decision("retry_candidate")
        self.assertIn("consume_continuation_once", result["required_checks"])
        self.assertIn("verify_remaining_budget_and_closeout", result["required_checks"])

    def test_known_benign_kinds_require_causal_repair(self):
        for kind in sorted(RECOVERABLE):
            with self.subTest(kind=kind):
                self.assert_decision("retry_candidate", kind=kind)
                self.assert_decision("defer", kind=kind, cause_corrected=False)

    def test_truncated_output_without_effect_proof_requires_reconciliation(self):
        self.assert_decision("reconcile", kind="output_truncated", effect="uncertain",
                             process_state="quiescent")
        self.assert_decision("defer", kind="output_truncated", effect="none_proven",
                             process_state="quiescent", proof_ref="")
        self.assert_decision("retry_candidate", kind="output_truncated", effect="none_proven",
                             process_state="quiescent")

    def test_security_takes_precedence_over_every_recovery_hint(self):
        for kind in sorted(SECURITY):
            with self.subTest(kind=kind):
                self.assert_decision("suspend", kind=kind, security_violation=False,
                                     effect=None, retries_used=None)
        self.assert_decision("suspend", security_violation=True)

    def test_missing_security_signal_defers(self):
        for value in (None, 0, "false"):
            with self.subTest(value=value):
                self.assert_decision("defer", security_violation=value)

    def test_uncertain_or_observed_effect_never_retries(self):
        for effect in ("observed", "uncertain", None, []):
            with self.subTest(effect=effect):
                self.assert_decision("reconcile", effect=effect)
        self.assert_decision("reconcile", kind="effect_uncertain")

    def test_live_or_unknown_process_never_retries(self):
        for process in ("running", "unknown", None, []):
            with self.subTest(process=process):
                self.assert_decision("reconcile", process_state=process)

    def test_inconsistent_observations_require_reconciliation(self):
        self.assert_decision("reconcile", effect="none_proven", process_state="not_started")
        self.assert_decision("reconcile", effect="not_started", process_state="quiescent")

    def test_retry_limit_and_circuit(self):
        self.assert_decision("suspend", retries_used=1)
        self.assert_decision("suspend", retries_used=2)
        self.assert_decision("defer", circuit_open=True)
        self.assert_decision("defer", circuit_open=None)
        for value in (True, -1, "0", 0.0, None):
            with self.subTest(value=value):
                self.assert_decision("defer", retries_used=value)

    def test_proof_and_repair_must_be_present_and_distinct(self):
        self.assert_decision("defer", proof_ref=" ")
        self.assert_decision("defer", repair_ref="")
        self.assert_decision("defer", repair_ref="proof:original")
        self.assert_decision("defer", cause_corrected="true")

    def test_functional_failure_is_correction_not_retry(self):
        self.assert_decision("correct", kind="test_failed")

    def test_budget_exhaustion_suspends(self):
        self.assert_decision("suspend", kind="budget_exhausted")

    def test_invalid_or_unknown_inputs_fail_closed(self):
        self.assert_decision("defer", kind=[])
        self.assert_decision("defer", kind="unknown")
        self.assert_decision("defer", failure_id="")
        for value in (None, [], {}, "wrong cwd"):
            with self.subTest(value=value):
                self.assertEqual(assess(value)["decision"], "defer")
                self.assertIs(assess(value)["authorizes_execution"], False)

    def test_cli_returns_assessment_without_state_or_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "observation.json"
            path.write_text(json.dumps(observation()))
            run = subprocess.run([sys.executable, str(ROOT / "jarvis.py"),
                                  "assess-recovery", str(path)],
                                 cwd=tmp, capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout), assess(observation()))
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_cli_invalid_json_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "observation.json"
            path.write_text("{")
            run = subprocess.run([sys.executable, str(ROOT / "jarvis.py"),
                                  "assess-recovery", str(path)],
                                 cwd=tmp, capture_output=True, text=True, timeout=15)
            self.assertNotEqual(run.returncode, 0)
            self.assertFalse(json.loads(run.stdout)["authorizes_execution"])
