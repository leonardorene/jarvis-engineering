"""Integrated offline demonstration of the v2 factory.

Runs real unittest contraproof and a disposable mutation; provider, reviewer
and containment observations are explicitly synthetic. No native dispatch,
real provider calls, database, host-network access or installation.
"""
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import budget_capacity
from continuity_authority import OfflineAuthority, artifact_digest, digest, project
from continuity_journal import ContinuityJournal
from factory_plan import compile_plan, next_actions
import operations_intel
import providers

ROOT = Path(__file__).resolve().parent
NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)
TS = "2026-11-29T19:20:00Z"
CHECKED = "2026-11-29T19:15:00Z"
UNTIL = "2026-11-29T19:30:00Z"
REVISION = "a" * 40
TEST_ID = "test_fixture.ResourceTest.test_create_failure_stops_preparation"


def mission_fixture():
    return {
        "contract_version": "1.0", "mission_id": "offline-demo", "state": "proposed",
        "objective": "Disposable resource provisioning regression",
        "source_refs": [{"kind": "spec", "ref": "fixture:resource-provisioning"}],
        "dependencies": {"explicit": [], "hypotheses": []}, "scope": ["fixture"],
        "acceptance_criteria": ["Failed exclusive create prevents later resource mutation"],
        "steps": [{"id": "s1", "title": "Run the provisioning regression", "gate": "unit"}],
        "roles": [{"role": "executor", "responsibility": "fixture execution", "independent_of": None},
                  {"role": "reviewer", "responsibility": "synthetic review", "independent_of": "executor"}],
        "quality_gates": {"profiles": ["service_logic"], "gates": ["unit"], "spec_required_gates": []},
        "risk": {"level": "low", "signals": [], "basis": "explicit", "human_review": "none"},
        "complexity": {"level": "low", "signals": []},
        "context_budget": {"bootstrap": "fixture", "search_stages": [], "rule": "synthetic"},
        "economy_policy": {"additional_cost_brl": 0, "reserve_percent": 5, "provider_selection": {}, "rules": []},
        "resilience": {"checkpoint_required": True, "ownership_claims": [], "isolated_worktree_required": True}
    }


def provider_fixture():
    def observed(**kw):
        return {"origin": "telemetry_fresh", "source_ref": "synthetic:fixture",
                "checked_at": CHECKED, "valid_until": UNTIL, **kw}
    return {"contract_version": "1.0", "provider": "codex",
            "auth": {"state": "authenticated", "origin": "telemetry_fresh",
                     "source_ref": "synthetic:fixture", "checked_at": CHECKED, "account_id": "fixture-account"},
            "availability": observed(state="usable"),
            "quota": observed(state="usable", used_percent=10, sampled_at=CHECKED),
            "routing": {"auto_enabled": True, "reason": "fixture"},
            "models": [{"model": "synthetic-model", "reasoning": ["low"], "tier": "low"}],
            "budget": observed(account_id="fixture-account", sampled_at=CHECKED,
                               additional_spend=observed(state="disabled", evidence="spend_limit_zero",
                                                         account_id="fixture-account"),
                               windows=[{"kind": "five_hour", "unit": "percent_of_window", "used_percent": 10,
                                         "resets_at": "2026-11-29T23:00:00Z"},
                                        {"kind": "weekly", "unit": "percent_of_window", "used_percent": 90,
                                         "resets_at": "2026-12-04T00:00:00Z"}])}


def _run_test(directory, source, label):
    directory.mkdir()
    module = directory / "implementation.py"
    module.write_text(source)
    # Test imports only the reviewed fixture copy and the packaged module dependencies.
    code = """
import importlib.util
from pathlib import Path
import sys
import unittest
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location("fixture_implementation", Path(__file__).with_name("implementation.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class ResourceTest(unittest.TestCase):
    def test_create_failure_stops_preparation(self):
        resource = {"id": "db", "kind": "database", "target": "fixture:db",
                    "owner": "fixture", "generation": 1}
        calls = []
        class Adapter:
            def __getattr__(self, name):
                def call(resource):
                    calls.append(name)
                    return False if name in ("exists", "create_exclusive") else True
                return call
        out = m.provision(resource, [resource], Adapter())
        self.assertEqual(out["status"], "QUARANTINE")
        self.assertEqual(calls, ["exists", "create_exclusive"])
"""
    (directory / "test_fixture.py").write_text("ROOT = " + repr(str(ROOT)) + "\n" + code)
    run = subprocess.run([sys.executable, str(ROOT / "discovery_gate.py"),
                          "--tests-dir", str(directory), "--id", TEST_ID, "--timeout", "20"],
                         capture_output=True, text=True, timeout=30)
    return run.returncode, json.loads(run.stdout)


def run():
    results = []
    def step(label, value):
        ok = bool(value)
        results.append({"step": label, "ok": ok})
        if not ok:
            raise RuntimeError(label)
    try:
        with tempfile.TemporaryDirectory(prefix="jarvis-v2-offline-") as tmp:
            root = Path(tmp)
            journal = ContinuityJournal(root)
            journal.initialize()
            mission = mission_fixture()
            md = providers.mission_digest(mission)
            resource = {"id": "worktree", "kind": "worktree", "target": "fixture:disposable",
                        "owner": "fixture-executor", "generation": 1}
            resources = {"mission_digest": md, "resources": [resource], "dependencies": ["python"],
                         "volumes": [{"id": "fixture-disk", "peak_bytes": 7, "floor_bytes": 10}]}
            matrix = [{"criterion": c, "invariant": "failed-create-stops", "tests": [TEST_ID],
                       "mutation_required": True} for c in ("ac-1", "gate:unit")]
            activities = [{"id": "test", "depends_on": [], "acceptance_indices": [0],
                           "gates": ["unit"], "quality": matrix}]
            plan = compile_plan(mission, activities, resources, {"five_hour": 4, "weekly": 4}, "offline-fixture")
            step("canonical plan and exact criterion coverage", plan["mission_digest"] == md)
            identity = {"repository": "fixture/repo", "host": "fixture-host", "checkout_id": "fixture-checkout",
                        "worktree": str(root), "owner": "fixture-executor", "generation": 1,
                        "revision": REVISION, "scope": ["fixture"], "provider": "codex",
                        "account_id": "fixture-account"}
            record = provider_fixture()
            budget = {w: {"work_pp": 1, "latency_pp": 2, "closeout_pp": 1} for w in budget_capacity.WINDOWS}
            quality = None
            def observe(operation, ident, activity, request, checkpoint):
                resource_obs = {"source": "trusted_offline_fixture", "mission_digest": md, "checked_at": CHECKED,
                                "valid_until": UNTIL, "resources": [{**resource, "state": "ready", "exclusive_verified": True}],
                                "dependencies": [{"id": "python", "status": "PASS"}],
                                "volumes": [{"id": "fixture-disk", "free_bytes": 20}],
                                "auth": {"status": "PASS", "noninteractive": True, "read_only_probe": True},
                                "containment": {"status": "PASS", "mandatory": True, "descendant_escape_blocked": True,
                                                "forbidden_destinations_blocked": True}}
                return {"source": "trusted_offline_fixture", "identity": identity,
                        "request_digest": digest(request), "checkpoint_digest": digest(checkpoint),
                        "checked_at": CHECKED, "valid_until": UNTIL, "provider_record": record,
                        "resources": resource_obs, "ownership_verified": True, "isolation_verified": True,
                        "resources_ready": True, "authorization_verified": True, "result_verified": True,
                        "quiescent": True, "quality_evidence": quality}
            authority = OfflineAuthority(journal, root, observe, lambda: NOW)
            def artifact(name, data):
                (root / name).write_text(json.dumps(data, sort_keys=True))
                return {name: artifact_digest(root, name)}
            checkpoint = artifact("checkpoint.json", plan)
            step("checkpoint publication", authority.apply(plan, "publish", "publish", identity,
                                                          manifest=checkpoint)["decision"] == "published")
            step("read-only planning", next_actions(journal.read(), plan)["candidates"] == ["test"])
            held = budget_capacity.reserve(journal, "r1", md, record, budget, NOW)
            step("weekly 90–95 bounded native-shaped capacity", held["decision"] == "held")
            claim = authority.apply(plan, "reserve", "claim", identity, activity="test", reservation_id="r1")
            step("bound synthetic claim", claim["decision"] == "admit" and not claim["authorizes_execution"])
            start = authority.apply(plan, "consume", "start", identity, activity="test", reservation_id="r1",
                                    claim_id=claim["claim_id"])
            step("single synthetic start", start["decision"] == "start_recorded" and not start["authorizes_execution"])
            replay = authority.apply(plan, "consume", "start", identity, activity="test", reservation_id="r1",
                                     claim_id=claim["claim_id"])
            step("duplicate start blocked", replay["decision"] == "defer")
            source = (ROOT / "resource_policy.py").read_text()
            anchor = "if adapter.create_exclusive(resource) is not True:"
            step("unique mutation anchor", source.count(anchor) == 1)
            mutant = source.replace(anchor, "if False:", 1)
            control_code, control = _run_test(root / "control", source, "control")
            mutant_code, adverse = _run_test(root / "mutant", mutant, "mutant")
            step("actual test control passed", control_code == 0 and control["verdict"] == "PASS")
            step("actual mutation caught by behavioral assertion",
                 mutant_code == 1 and adverse["tests"][TEST_ID]["status"] == "failed")
            run_manifest = artifact("run.json", control)
            mutation_manifest = artifact("mutation.json", adverse)
            review_manifest = artifact("review.json", {"class": "synthetic review fixture only", "revision": REVISION})
            mutation = {"invariant": "failed-create-stops", "base_revision": REVISION, "environment": "offline-fixture",
                        "control": "PASS", "mutant": "FAIL", "failure_kind": "expected_behavioral_contraproof",
                        "test_id": TEST_ID, "mutant_digest": hashlib.sha256(mutant.encode()).hexdigest(),
                        "manifest": mutation_manifest}
            quality = {"source": "trusted_offline_fixture", "revision": REVISION, "environment": "offline-fixture",
                       "executor": identity["owner"], "suite_verdict": control["verdict"], "exit_code": control_code,
                       "collected_ids": control["collected"], "executed": [{"id": k, **v} for k, v in control["tests"].items()],
                       "run_manifest": run_manifest,
                       "criteria": [{"criterion": r["criterion"], "invariant": r["invariant"], "status": "passed",
                                     "tests": r["tests"], "mutation": mutation} for r in matrix],
                       "review": {"reviewer": "synthetic-reviewer", "status": "passed", "revision": REVISION,
                                  "environment": "offline-fixture", "checked_at": CHECKED, "valid_until": UNTIL,
                                  "manifest": review_manifest}}
            complete_quality = quality
            quality = None
            denied = authority.apply(plan, "finish", "bad-result", identity, activity="test", claim_id=claim["claim_id"],
                                     verdict="passed", manifest=run_manifest)
            step("missing quality cannot accept", denied["decision"] == "defer")
            quality = complete_quality
            accepted = authority.apply(plan, "finish", "good-result", identity, activity="test", claim_id=claim["claim_id"],
                                       verdict="passed", manifest=run_manifest)
            step("quality-integrated finish", accepted["decision"] == "recorded")
            step("journal-derived acceptance", project(journal.read(), plan)["activities"]["test"]["state"] == "passed")
            def reconciled(rid, hold):
                sample = copy.deepcopy(record)
                sample["budget"]["checked_at"] = sample["budget"]["sampled_at"] = "2026-11-29T19:19:00Z"
                return {"source": "trusted_offline_fixture", "reservation_event": rid,
                        "hold_digest": budget_capacity._hold_digest(hold), "quiescent": True,
                        "effects_reconciled": True, "proof_ref": "synthetic:terminal",
                        "settled_at": "2026-11-29T19:17:00Z", "checked_at": TS, "provider_record": sample}
            step("budget reconciliation", budget_capacity.reconcile(journal, "r1", "release", reconciled,
                                                                     lambda: NOW)["decision"] == "released"
                 and not budget_capacity.active_holds(journal.read()))
            operations_intel.record_turn(journal, {"provider": "codex", "account_id": "fixture-account",
                                                  "turn_id": "synthetic-turn", "agent_id": identity["owner"],
                                                  "model": "synthetic-model", "mission_id": mission["mission_id"],
                                                  "claim_id": claim["claim_id"], "phase": "validation",
                                                  "proof_class": "offline_fixture", "source_ref": "synthetic:no-provider-call",
                                                  "observed_at": TS, "tokens": {k: None for k in
                                                  (*operations_intel.TOKEN_FIELDS, "reasoning_subset")},
                                                  "elapsed_seconds": None, "api_equivalent_usd": None, "actual_usd": None})
            report = operations_intel.usage_report(journal.read(), proof_class="offline_fixture",
                                                   start="2026-11-29T00:00:00Z", end="2026-11-30T00:00:00Z")
            step("unknown telemetry remains unknown", report["turns"] == 1 and report["tokens_per_accepted"] is None
                 and report["groups"][0]["processed_tokens_complete_turns"] is None)
            return {"ok": True, "status": "OFFLINE_VALIDATED", "steps": results,
                    "native_status": "NOT_RUN", "limits": ["synthetic provider, identity, containment and review",
                    "no Traycer dispatch", "no native release acceptance"]}
    except Exception as exc:
        return {"ok": False, "status": "FAILED", "steps": results, "error": str(exc), "native_status": "NOT_RUN"}


if __name__ == "__main__":
    result = run()
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["ok"] else 1)
