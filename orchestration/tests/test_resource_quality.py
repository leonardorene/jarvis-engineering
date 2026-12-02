import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import resource_policy
import quality_gate
from continuity_authority import verify_manifest
from test_native_budget import NOW


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.resource = {"id": "db", "kind": "database", "target": "fixture:db-new",
                         "owner": "mission-1", "generation": 1}
        self.plan = {"mission_digest": "sha256:" + "a"*64, "resources": [self.resource],
                     "dependencies": ["postgres"], "volumes": [{"id": "disk", "peak_bytes": 7, "floor_bytes": 10}]}
        self.obs = {"source": "trusted_offline_fixture", "mission_digest": "sha256:" + "a"*64,
                    "checked_at": "2026-11-29T19:15:00Z", "valid_until": "2026-11-29T19:30:00Z",
                    "resources": [{**self.resource, "exclusive_verified": True, "state": "ready"}],
                    "dependencies": [{"id": "postgres", "status": "PASS"}],
                    "volumes": [{"id": "disk", "free_bytes": 17}],
                    "auth": {"status": "PASS", "noninteractive": True, "read_only_probe": True},
                    "containment": {"status": "PASS", "mandatory": True, "descendant_escape_blocked": True,
                                    "forbidden_destinations_blocked": True}}

    def verdict(self, expected):
        result = resource_policy.assess(self.plan, self.obs, NOW)
        self.assertEqual(result["verdict"], expected, result)
        self.assertFalse(result["authorizes_execution"])
        return result

    def test_positive_and_peak_floor(self):
        self.verdict("PASS")
        self.obs["volumes"][0]["free_bytes"] = 16
        self.assertIn("disk_peak_or_floor_insufficient:disk", self.verdict("BLOCKED")["reasons"])

    def test_exact_target_owner_and_generation(self):
        for key, value in (("owner", "old"), ("generation", 2), ("target", "fixture:other"),
                           ("exclusive_verified", False)):
            with self.subTest(key=key):
                saved = self.obs["resources"][0].copy()
                self.obs["resources"][0][key] = value
                self.verdict("BLOCKED")
                self.obs["resources"][0] = saved
        self.obs["resources"].append({**self.obs["resources"][0], "id": "other"})
        self.verdict("BLOCKED")

    def test_unknown_auth_dependency_and_containment(self):
        for group, field, value in (("auth", "noninteractive", False),
                                     ("containment", "mandatory", False),
                                     ("containment", "descendant_escape_blocked", False),
                                     ("containment", "forbidden_destinations_blocked", False)):
            with self.subTest(group=group, field=field):
                saved = self.obs[group][field]
                self.obs[group][field] = value
                self.verdict("BLOCKED")
                self.obs[group][field] = saved
        self.obs["dependencies"][0]["status"] = "UNKNOWN"
        self.verdict("BLOCKED")

    def test_stale_and_duplicate_observations(self):
        self.obs["valid_until"] = "2026-11-29T19:19:00Z"
        self.verdict("BLOCKED")
        self.obs["valid_until"] = "2026-11-29T19:30:00Z"
        self.obs["resources"].append(self.obs["resources"][0])
        self.verdict("BLOCKED")

    def test_provision_failure_never_executes_later_stages(self):
        class Adapter:
            def __init__(self, fail=None):
                self.fail = fail
                self.calls = []
            def __getattr__(self, name):
                def invoke(resource):
                    self.calls.append(name)
                    return (self.fail == name) if name == "exists" else (self.fail != name)
                return invoke
        sequence = ["exists", "create_exclusive", "verify_created_identity", "assign_owner",
                    "verify_owner", "prepare", "verify_owner"]
        for name in sequence[:-1]:
            with self.subTest(failure=name):
                adapter = Adapter(name)
                result = resource_policy.provision(self.resource, [self.resource], adapter)
                self.assertNotEqual(result["status"], "READY")
                self.assertEqual(adapter.calls, sequence[:sequence.index(name)+1])
                self.assertFalse(result["authorized_for_use"])
        adapter = Adapter()
        result = resource_policy.provision(self.resource, [self.resource], adapter)
        self.assertEqual(result["status"], "READY")
        self.assertEqual(adapter.calls, sequence)
        adapter = Adapter()
        self.assertEqual(resource_policy.provision(self.resource, [], adapter)["status"], "BLOCKED")
        self.assertEqual(adapter.calls, [])


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.revision = "b"*40
        self.req = [{"criterion": "C1", "invariant": "exact-owner", "tests": ["test_a.A.test_x"],
                     "mutation_required": True}]
        def artifact(name):
            data = name.encode()
            (self.root / name).write_bytes(data)
            return {name: hashlib.sha256(data).hexdigest()}
        self.ev = {"source": "trusted_offline_fixture", "revision": self.revision, "environment": "fixture",
                   "executor": "executor", "suite_verdict": "PASS", "exit_code": 0,
                   "collected_ids": ["test_a.A.test_x"],
                   "executed": [{"id": "test_a.A.test_x", "status": "passed", "assertions_executed": 1}],
                   "run_manifest": artifact("run.json"),
                   "criteria": [{"criterion": "C1", "invariant": "exact-owner", "status": "passed",
                                 "tests": ["test_a.A.test_x"], "mutation": {"invariant": "exact-owner",
                                  "base_revision": self.revision, "environment": "fixture",
                                  "control": "PASS", "mutant": "FAIL", "failure_kind": "expected_behavioral_contraproof",
                                  "test_id": "test_a.A.test_x", "mutant_digest": "a"*64, "manifest": artifact("mutation.json")}}],
                   "review": {"reviewer": "reviewer", "status": "passed", "revision": self.revision,
                              "environment": "fixture", "checked_at": "2026-11-29T19:15:00Z",
                              "valid_until": "2026-11-29T19:30:00Z", "manifest": artifact("review.json")}}

    def verdict(self, expected):
        result = quality_gate.assess(self.req, self.ev, revision=self.revision, environment="fixture",
                                     executor="executor", verify=lambda m: verify_manifest(self.root, m), now=NOW)
        self.assertEqual(result["verdict"], expected, result)
        self.assertFalse(result["authorizes_execution"])
        return result

    def test_positive_and_artifact_drift(self):
        self.verdict("PASS")
        (self.root / "mutation.json").write_text("changed")
        self.verdict("BLOCKED")

    def test_skip_and_zero_assertions_never_pass(self):
        self.ev["executed"][0]["status"] = "skipped"
        self.verdict("BLOCKED")
        self.ev["executed"][0].update(status="passed", assertions_executed=0)
        self.verdict("BLOCKED")

    def test_missing_criterion_duplicate_and_forged_test_id(self):
        original = copy.deepcopy(self.ev)
        self.ev["criteria"] = []
        self.verdict("BLOCKED")
        self.ev = copy.deepcopy(original)
        self.ev["executed"].append(self.ev["executed"][0])
        self.verdict("BLOCKED")
        self.ev = original
        self.ev["collected_ids"] = ["test_a.A.fake"]
        self.verdict("BLOCKED")

    def test_revision_environment_review_and_mutation_binding(self):
        original = copy.deepcopy(self.ev)
        self.ev["review"]["reviewer"] = "executor"
        self.verdict("BLOCKED")
        self.ev = copy.deepcopy(original)
        self.ev["revision"] = "c"*40
        self.verdict("BLOCKED")
        self.ev = copy.deepcopy(original)
        self.ev["environment"] = "other"
        self.verdict("BLOCKED")
        self.ev = original
        self.ev["criteria"][0]["mutation"]["failure_kind"] = "setup_error"
        self.verdict("BLOCKED")
