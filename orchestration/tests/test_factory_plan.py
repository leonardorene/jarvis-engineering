import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import factory_plan
import offline_demo
import providers


class FactoryPlanTests(unittest.TestCase):
    def setUp(self):
        self.mission = offline_demo.mission_fixture()
        self.resource = {"mission_digest": providers.mission_digest(self.mission), "resources": [],
                         "dependencies": [], "volumes": []}
        self.activities = [{"id": "a", "depends_on": [], "acceptance_indices": [0], "gates": ["unit"],
                            "quality": [{"criterion": c, "invariant": "invariant", "tests": ["test_a.A.test_x"],
                                         "mutation_required": True} for c in ("ac-1", "gate:unit")]}]

    def compile(self):
        return factory_plan.compile_plan(self.mission, self.activities, self.resource,
                                         {"five_hour": 4, "weekly": 4}, "fixture")

    def test_canonical_mapping_preserves_all_acceptance_and_gate_ids(self):
        plan = self.compile()
        self.assertEqual(set(r["criterion"] for r in plan["quality_requirements"]["a"]), {"ac-1", "gate:unit"})

    def test_missing_gate_or_acceptance_mapping_is_rejected(self):
        self.activities[0]["quality"].pop()
        with self.assertRaises(ValueError):
            self.compile()
        self.activities[0]["gates"] = []
        with self.assertRaises(ValueError):
            self.compile()

    def test_profile_cannot_be_downgraded_by_declared_gate_subset(self):
        self.mission["quality_gates"]["profiles"] = ["high_risk"]
        self.resource["mission_digest"] = providers.mission_digest(self.mission)
        with self.assertRaisesRegex(ValueError, "not fully mapped"):
            self.compile()

    def test_canonical_scope_is_preserved(self):
        self.mission["scope"] = ["./Fixture/"]
        self.resource["mission_digest"] = providers.mission_digest(self.mission)
        self.assertEqual(self.compile()["mission_scope"], ["fixture"])

    def test_duplicate_criterion_or_cycle_is_rejected(self):
        self.activities.append({**copy.deepcopy(self.activities[0]), "id": "b"})
        with self.assertRaises(ValueError):
            self.compile()
        self.activities.pop()
        self.activities[0]["depends_on"] = ["a"]
        with self.assertRaises(ValueError):
            self.compile()

    def test_integrated_factory_demonstration(self):
        result = offline_demo.run()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "OFFLINE_VALIDATED")
        self.assertEqual(result["native_status"], "NOT_RUN")
