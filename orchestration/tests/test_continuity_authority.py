import copy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from continuity_authority import OfflineAuthority, artifact_digest, project, digest, root_epoch, graph
from continuity_journal import ContinuityJournal
from budget_capacity import reserve, reconcile, _hold_digest
from test_budget_capacity import record, plan as budget_plan
from test_native_budget import NOW


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = ContinuityJournal(self.root)
        self.journal.initialize()
        self.plan = {"mission_id": "m1", "mission_digest": "sha256:" + "a" * 64, "budget_cap_pp": {"five_hour": 12, "weekly": 12},
                     "activities": [{"id": "a", "depends_on": []},
                                    {"id": "b", "depends_on": ["a"]},
                                    {"id": "c", "depends_on": []}]}
        self.resource = {"id": "worktree", "kind": "worktree", "target": "fixture:worktree", "owner": "fixture-agent", "generation": 1}
        self.plan.update(environment="fixture", mission_scope=["repo/src"], resource_requirements={"mission_digest": self.plan["mission_digest"], "resources": [self.resource], "dependencies": ["python"], "volumes": [{"id": "disk", "peak_bytes": 7, "floor_bytes": 10}]}, quality_requirements={i: [{"criterion": i, "invariant": "fixture:" + i, "tests": ["test_fixture.A.test_one"], "mutation_required": False}] for i in ("a", "b", "c")})
        self.identity = {"repository": "fixture/repo", "host": "fixture-host",
                         "checkout_id": "checkout-1", "worktree": "/fixture/tree",
                         "owner": "fixture-agent", "generation": 1, "revision": "b" * 40,
                         "scope": ["repo/src"], "provider": "codex", "account_id": "acct-1"}
        self.record = record(weekly=20)
        self.flags = dict(ownership_verified=True, isolation_verified=True,
                          resources_ready=True, authorization_verified=True,
                          result_verified=True, quiescent=True, invalidation_verified=True,
                          recovery_verified=True, failure_kind="test_failed", effect="none_proven",
                          boundary_verified=True, effect_reconciled=True)
        self.authority = OfflineAuthority(self.journal, self.root, self.observe, lambda: NOW)
        self.checkpoint = self.artifact("checkpoint.txt", "initial")
        self.proof = self.artifact("result.txt", "fixture result")
        self.run_proof = self.artifact("run.json", "fixture test evidence")
        self.review_proof = self.artifact("review.json", "fixture review evidence")
        self.resource_free = 20
        self.quality_pass = True
        self.assertEqual(self.call("publish", "publish", manifest=self.checkpoint)["decision"], "published")
        self.assertEqual(reserve(self.journal, "r1", self.plan["mission_digest"], self.record,
                                 budget_plan(), NOW)["decision"], "held")

    def artifact(self, name, content):
        (self.root / name).write_text(content)
        return {name: artifact_digest(self.root, name)}

    def observe(self, operation, identity, activity, request, checkpoint):
        resources = {"source": "trusted_offline_fixture", "mission_digest": self.plan["mission_digest"],
                     "checked_at": "2026-11-29T19:15:00Z", "valid_until": "2026-11-29T19:30:00Z",
                     "resources": [{**self.resource, "exclusive_verified": True, "state": "ready"}],
                     "dependencies": [{"id": "python", "status": "PASS"}],
                     "volumes": [{"id": "disk", "free_bytes": self.resource_free}],
                     "auth": {"status": "PASS", "noninteractive": True, "read_only_probe": True},
                     "containment": {"status": "PASS", "mandatory": True, "descendant_escape_blocked": True, "forbidden_destinations_blocked": True}}
        quality = {"source": "trusted_offline_fixture", "revision": self.identity["revision"], "environment": "fixture",
                   "executor": self.identity["owner"], "suite_verdict": "PASS", "exit_code": 0,
                   "collected_ids": ["test_fixture.A.test_one"],
                   "executed": [{"id": "test_fixture.A.test_one", "status": "passed" if self.quality_pass else "skipped", "assertions_executed": 1}],
                   "run_manifest": self.run_proof, "criteria": [{"criterion": activity, "invariant": "fixture:" + str(activity), "status": "passed", "tests": ["test_fixture.A.test_one"]}],
                   "review": {"reviewer": "fixture-reviewer", "status": "passed", "revision": self.identity["revision"], "environment": "fixture", "checked_at": "2026-11-29T19:15:00Z", "valid_until": "2026-11-29T19:30:00Z", "manifest": self.review_proof}}
        return {"identity": self.identity, "source": "trusted_offline_fixture",
                "checked_at": "2026-11-29T19:15:00Z",
                "valid_until": "2026-11-29T19:30:00Z",
                "provider_record": self.record, "request_digest": digest(request),
                "checkpoint_digest": digest(checkpoint), "resources": resources, "quality_evidence": quality, **self.flags}

    def call(self, op, key, **kw):
        result = self.authority.apply(self.plan, op, key, kw.pop("identity", self.identity), **kw)
        self.assertFalse(result["authorizes_execution"])
        return result

    def claim(self):
        r = self.call("reserve", "claim-a", activity="a", reservation_id="r1")
        self.assertEqual(r["decision"], "admit", r)
        return r["claim_id"]

    def consume(self, claim, key="start"):
        return self.call("consume", key, activity="a", reservation_id="r1", claim_id=claim)

    def enable_role_contract(self, failover=False):
        self.plan["roles"]={"root":"fixture-root","executor":"fixture-agent","reviewer":"fixture-reviewer"}
        if failover:
            self.plan["root_failover"] = [
                {"id": "fixture-root", "provider": "claude", "account_id": "acct-1", "budget": budget_plan()},
                {"id": "fallback-root", "provider": "codex", "account_id": "acct-1", "budget": budget_plan()}]
        directory=self.root/"role-journal";directory.mkdir()
        self.journal=ContinuityJournal(directory);self.journal.initialize()
        self.authority=OfflineAuthority(self.journal,self.root,self.observe,lambda:NOW)
        self.role_changes={}
        def observe(operation, identity, activity, request, checkpoint):
            fact=self.observe(operation,identity,activity,request,checkpoint)
            fact["controller_id"]="fixture-root"
            if failover:
                fact["controller_epoch"] = 0
            if operation=="finish":
                handoff={"mission_id":self.plan["mission_id"],"plan_digest":digest(self.plan),
                         "claim_id":request["claim_id"],"revision":identity["revision"],
                         "sender":"fixture-agent","recipient":"fixture-reviewer","status":"passed",
                         "criteria":{activity:"PASS"},"artifacts":{**self.proof,**self.run_proof},
                         "blockers":[],"next_activity":"review"}
                handoff.update(self.role_changes.get("handoff",{}))
                fact["review_handoff"]=handoff
                review=fact["quality_evidence"]["review"]
                review.update(claim_id=request["claim_id"],plan_digest=digest(self.plan),
                              handoff_digest=digest(handoff))
                review.update(self.role_changes.get("review",{}))
            fact.update(self.role_changes.get("fact",{}))
            return fact
        self.authority.observe=observe
        self.assertEqual(self.call("publish","publish",manifest=self.checkpoint)["decision"],"published")
        self.assertEqual(reserve(self.journal,"r1",self.plan["mission_digest"],self.record,budget_plan(),NOW)["decision"],"held")

    def root_observation(self, **changes):
        manifest = self.artifact("supervisor.json", "independent synthetic root failure and fencing")
        def observe(context):
            return {"source": "trusted_offline_fixture", "context_digest": digest(context),
                    "checked_at": NOW.isoformat(), "security_violation": False,
                    "failure_kind": "provider_quota_exhausted", "old_root_fenced": True,
                    "children_quiescent": True, "authorization_verified": True,
                    "candidate_identity_verified": True, "manifest": manifest,
                    "provider_record": self.record, **changes}
        return observe

    def test_root_rotation_preserves_started_claim_and_rejects_old_root(self):
        self.enable_role_contract(failover=True)
        claim = self.claim()
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        before = project(self.journal.read(), self.plan)
        result = self.authority.rotate_root(self.plan, "rotate", self.root_observation())
        self.assertEqual(result["decision"], "rotated", result)
        self.assertIs(result["authorizes_execution"], False)
        self.assertEqual(project(self.journal.read(), self.plan), before)
        self.assertEqual(root_epoch(self.journal.read(), self.plan),
                         {"id": "fallback-root", "epoch": 1})
        self.assertEqual(self.consume(claim, "old-root")["reason"], "root_identity_unverified")
        self.role_changes = {"fact": {"controller_id": "fallback-root", "controller_epoch": 0}}
        self.assertEqual(self.consume(claim, "wrong-epoch")["reason"], "root_epoch_unverified")
        self.role_changes = {"fact": {"controller_id": "fallback-root", "controller_epoch": 1}}
        self.assertEqual(self.consume(claim, "new-root")["decision"], "defer")
        self.assertEqual(self.call("uncertain", "record-cut", activity="a", claim_id=claim,
                                   verdict="uncertain")["decision"], "recorded")
        self.assertEqual(project(self.journal.read(), self.plan)["activities"]["a"]["state"], "uncertain")
        self.assertEqual(sum(e["kind"] == "ec:consume" for e in self.journal.read()), 1)
        self.assertEqual(self.authority.rotate_root(self.plan, "rotate", self.root_observation())["reason"],
                         "root_rotation_already_recorded")
        self.assertEqual(self.authority.rotate_root(self.plan, "again", self.root_observation())["reason"],
                         "no_preauthorized_root_remaining")

    def test_root_rotation_fails_closed_on_unverified_facts_and_capacity(self):
        self.enable_role_contract(failover=True)
        cases = (
            ({"old_root_fenced": False}, "root_fencing_or_authorization_unverified"),
            ({"children_quiescent": False}, "root_fencing_or_authorization_unverified"),
            ({"authorization_verified": False}, "root_fencing_or_authorization_unverified"),
            ({"candidate_identity_verified": False}, "root_fencing_or_authorization_unverified"),
            ({"security_violation": True}, "root_failure_not_eligible"),
            ({"failure_kind": "budget_exhausted"}, "root_failure_not_eligible"),
            ({"context_digest": "bad"}, "supervisor_observation_unverified"),
            ({"checked_at": "2026-11-29T19:15:00Z"}, "supervisor_observation_stale"),
            ({"provider_record": record(weekly=95)}, "replacement_capacity_unverified"),
            ({"manifest": self.checkpoint}, "independent_supervisor_evidence_required"),
        )
        for index, (changes, reason) in enumerate(cases):
            with self.subTest(changes=changes):
                result = self.authority.rotate_root(self.plan, "bad-" + str(index),
                                                    self.root_observation(**changes))
                self.assertEqual(result["reason"], reason, result)
                self.assertIs(result["authorizes_execution"], False)
        self.assertEqual(root_epoch(self.journal.read(), self.plan)["epoch"], 0)
        self.assertFalse(any(e["kind"] == "root:rotate" for e in self.journal.read()))

    def test_concurrent_root_rotation_records_one_transfer(self):
        self.enable_role_contract(failover=True)
        observe = self.root_observation()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: self.authority.rotate_root(
                self.plan, "rotate-" + str(i), observe), range(8)))
        self.assertEqual(sum(r["decision"] == "rotated" for r in results), 1, results)
        self.assertEqual(sum(e["kind"] == "root:rotate" for e in self.journal.read()), 1)

    def test_root_policy_rejects_same_provider_and_role_collisions(self):
        self.enable_role_contract(failover=True)
        for patch in ({"provider": "claude"}, {"id": "fixture-reviewer"}, {"id": "fixture-agent"}):
            plan = copy.deepcopy(self.plan)
            plan["root_failover"][1].update(patch)
            with self.assertRaises(ValueError):
                graph(plan)

    def test_root_rotation_never_overrides_stop_or_corrupt_checkpoint(self):
        self.enable_role_contract(failover=True)
        (self.root / "checkpoint.txt").write_text("tampered")
        result = self.authority.rotate_root(self.plan, "drift", self.root_observation())
        self.assertEqual(result["decision"], "reject", result)
        (self.root / "checkpoint.txt").write_text("initial")
        self.assertEqual(self.call("stop", "stop")["decision"], "stopped")
        self.assertEqual(self.authority.rotate_root(self.plan, "stopped", self.root_observation())["reason"],
                         "mission_stopped_or_checkpoint_missing")

    def test_role_contract_requires_assigned_executor_and_root(self):
        self.enable_role_contract()
        other={**self.identity,"owner":"fixture-reviewer"}
        self.assertEqual(self.call("reserve","claim-a",activity="a",reservation_id="r1",identity=other)["reason"],
                         "executor_not_assigned")
        self.role_changes={"fact":{"controller_id":"fixture-agent"}}
        self.assertEqual(self.call("reserve","claim-a",activity="a",reservation_id="r1")["reason"],
                         "root_identity_unverified")
        self.role_changes={}
        self.claim()

    def test_role_contract_review_exact_claim_criteria_and_artifacts(self):
        self.enable_role_contract()
        claim=self.claim()
        self.assertEqual(self.consume(claim)["decision"],"start_recorded")
        for changes in ({"review":{"reviewer":"other"}},
                        {"review":{"claim_id":"c"*64}},
                        {"review":{"handoff_digest":"c"*64}},
                        {"handoff":{"criteria":{"unrelated":"PASS"}}},
                        {"handoff":{"recipient":"fixture-root"}},
                        {"handoff":{"artifacts":self.proof}}):
            with self.subTest(changes=changes):
                self.role_changes=changes
                self.assertEqual(self.call("finish","finish",activity="a",claim_id=claim,verdict="passed",manifest=self.proof)["reason"],
                                 "assigned_independent_review_not_bound")
        self.role_changes={}
        self.assertEqual(self.call("finish","finish",activity="a",claim_id=claim,verdict="passed",manifest=self.proof)["decision"],"recorded")

    def test_reserve_replay_and_single_use_start(self):
        claim = self.claim()
        replay = self.call("reserve", "claim-a", activity="a", reservation_id="r1")
        self.assertEqual((replay["decision"], replay["claim_id"]), ("resume", claim))
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        self.assertEqual(self.consume(claim)["decision"], "defer")
        self.assertEqual(self.consume(claim, "other-start")["decision"], "defer")
        self.assertEqual(self.call("reserve", "claim-a", activity="a", reservation_id="r1")["decision"], "defer")
        self.assertEqual(sum(e["kind"] == "ec:consume" for e in self.journal.read()), 1)

    def test_full_identity_mismatch_never_resumes(self):
        self.claim()
        for field, value in (("owner", "other"), ("generation", 2), ("worktree", "/other"),
                             ("checkout_id", "checkout-2"), ("revision", "c" * 40),
                             ("host", "other"), ("scope", ["repo/other"])):
            with self.subTest(field=field):
                other = {**self.identity, field: value}
                self.assertEqual(self.call("reserve", "claim-a", activity="a",
                                           reservation_id="r1", identity=other)["decision"], "reject")

    def test_stop_before_consume_blocks_start(self):
        claim = self.claim()
        self.assertEqual(self.call("stop", "stop")["decision"], "stopped")
        self.assertEqual(self.consume(claim)["decision"], "defer")

    def test_checkpoint_drift_blocks_replay_and_start(self):
        claim = self.claim()
        (self.root / "checkpoint.txt").write_text("different")
        self.assertEqual(self.consume(claim)["decision"], "reject")
        self.assertEqual(self.call("reserve", "claim-a", activity="a", reservation_id="r1")["decision"], "reject")

    def test_missing_and_symlink_artifact_fail(self):
        claim = self.claim()
        (self.root / "checkpoint.txt").unlink()
        self.assertEqual(self.consume(claim)["decision"], "reject")
        (self.root / "checkpoint.txt").symlink_to(self.root / "result.txt")
        self.assertEqual(self.consume(claim)["decision"], "reject")

    def test_uncertain_preserves_attempt_and_blocks_new_work(self):
        claim = self.claim()
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        self.assertEqual(self.call("uncertain", "cut", activity="a", claim_id=claim,
                                   verdict="uncertain")["decision"], "recorded")
        self.assertEqual(self.consume(claim, "second")["decision"], "defer")
        self.assertEqual(self.call("reserve", "new", activity="a", reservation_id="r1")["decision"], "defer")
        state = project(self.journal.read(), self.plan)
        self.assertEqual(state["activities"]["a"]["state"], "uncertain")
        self.assertEqual(len(state["failures"]), 1)

    def test_dependency_and_selective_invalidation(self):
        self.assertEqual(self.call("reserve", "premature", activity="b", reservation_id="r1")["decision"], "defer")
        claim = self.claim()
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        self.assertEqual(self.call("finish", "finish", activity="a", claim_id=claim,
                                   verdict="passed", manifest=self.proof)["decision"], "recorded")
        self.assertEqual(reserve(self.journal, "r2", self.plan["mission_digest"], self.record,
                                 budget_plan(), NOW)["decision"], "held")
        self.assertEqual(self.call("reserve", "claim-b", activity="b", reservation_id="r2")["decision"], "admit")
        self.assertEqual(self.call("invalidate", "invalidate", activity="a")["decision"], "recorded")
        state = project(self.journal.read(), self.plan)
        self.assertEqual(set(state["invalidated"]), {"a", "b"})
        self.assertNotIn("c", state["invalidated"])
        self.assertEqual(state["activities"]["a"]["state"], "passed")

    def test_observation_or_budget_change_blocks_consume(self):
        claim = self.claim()
        self.flags["ownership_verified"] = False
        self.assertEqual(self.consume(claim)["decision"], "defer")
        self.flags["ownership_verified"] = True
        self.record["budget"]["windows"][1]["used_percent"] = 95
        self.assertEqual(self.consume(claim)["decision"], "defer")

    def test_concurrent_consumption_records_one_start(self):
        claim = self.claim()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: self.consume(claim, "start-" + str(i)), range(8)))
        self.assertEqual(sum(r["decision"] == "start_recorded" for r in results), 1, results)
        self.assertEqual(sum(e["kind"] == "ec:consume" for e in self.journal.read()), 1)

    def test_failed_result_is_cumulative_and_no_snapshot_reset(self):
        claim = self.claim()
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        self.assertEqual(self.call("finish", "failed", activity="a", claim_id=claim,
                                   verdict="failed", manifest=self.proof)["decision"], "recorded")
        self.assertEqual(self.call("reserve", "retry", activity="a", reservation_id="r1")["decision"], "defer")
        state = project(self.journal.read(), self.plan)
        self.assertEqual(state["activities"]["a"]["state"], "failed")
        self.assertEqual(len(state["failures"]), 1)

    def test_active_claim_cannot_be_reconciled_away(self):
        claim = self.claim()
        def must_not_observe(*args):
            self.fail("active claim must block before observation")
        self.assertEqual(reconcile(self.journal, "r1", "release", must_not_observe, lambda: NOW)["reason"],
                         "claim_not_terminal")
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        self.assertEqual(reconcile(self.journal, "r1", "release", must_not_observe, lambda: NOW)["reason"],
                         "claim_not_terminal")

    def test_second_mission_cannot_claim_shared_account(self):
        self.claim()
        plan2 = {**self.plan, "mission_id": "m2", "mission_digest": "sha256:" + "c" * 64,
                 "activities": [{"id": "a", "depends_on": []}],
                 "resource_requirements": {**self.plan["resource_requirements"], "mission_digest": "sha256:" + "c" * 64},
                 "quality_requirements": {"a": self.plan["quality_requirements"]["a"]}}
        original_observe = self.authority.observe
        def observe(*args):
            fact = original_observe(*args)
            fact["resources"]["mission_digest"] = plan2["mission_digest"]
            return fact
        self.authority.observe = observe
        self.assertEqual(self.authority.apply(plan2, "publish", "pub", self.identity,
                                             manifest=self.checkpoint)["decision"], "published")
        self.assertEqual(reserve(self.journal, "r2", plan2["mission_digest"], self.record,
                                 budget_plan(), NOW)["decision"], "held")
        result = self.authority.apply(plan2, "reserve", "claim", self.identity,
                                      activity="a", reservation_id="r2")
        self.assertEqual(result["reason"], "cross_mission_claim_conflict")

    def finish_failed(self):
        claim = self.claim()
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        self.assertEqual(self.call("finish", "fail-1", activity="a", claim_id=claim,
                                   verdict="failed", manifest=self.proof)["decision"], "recorded")
        return claim

    def release_first(self):
        def observe(rid, hold):
            sample = copy.deepcopy(self.record)
            sample["budget"]["checked_at"] = sample["budget"]["sampled_at"] = "2026-11-29T19:19:00Z"
            return {"source": "trusted_offline_fixture", "reservation_event": rid,
                    "hold_digest": _hold_digest(hold), "quiescent": True,
                    "effects_reconciled": True, "proof_ref": "fixture:result",
                    "settled_at": "2026-11-29T19:17:00Z", "checked_at": "2026-11-29T19:20:00Z",
                    "provider_record": sample}
        self.assertEqual(reconcile(self.journal, "r1", "release-1", observe, lambda: NOW)["decision"], "released")

    def test_one_causal_retry_preserves_failure_and_second_failure_opens_circuit(self):
        first = self.finish_failed()
        self.assertEqual(reserve(self.journal, "r2", self.plan["mission_digest"], self.record,
                                 budget_plan(), NOW)["decision"], "held")
        repair = self.artifact("repair.txt", "causal repair")
        self.assertEqual(self.call("retry", "retry-1", activity="a", reservation_id="r2",
                                   manifest=repair)["reason"], "previous_budget_not_reconciled")
        self.release_first()
        self.assertEqual(self.call("retry", "bad-repair", activity="a", reservation_id="r2",
                                   manifest=self.proof)["reason"], "repair_must_be_new_evidence")
        self.flags["recovery_verified"] = False
        self.assertEqual(self.call("retry", "unverified", activity="a", reservation_id="r2",
                                   manifest=repair)["decision"], "defer")
        self.flags["recovery_verified"] = True
        second = self.call("retry", "retry-1", activity="a", reservation_id="r2", manifest=repair)
        self.assertEqual(second["decision"], "admit", second)
        self.assertNotEqual(first, second["claim_id"])
        self.assertEqual(self.call("consume", "start-2", activity="a", reservation_id="r2",
                                   claim_id=second["claim_id"])["decision"], "start_recorded")
        self.assertEqual(self.call("finish", "fail-2", activity="a", claim_id=second["claim_id"],
                                   verdict="failed", manifest=self.proof)["decision"], "recorded")
        state = project(self.journal.read(), self.plan)
        self.assertEqual(len(state["failures"]), 2)
        self.assertEqual([a["attempt"] for a in state["activities"]["a"]["attempts"]], [1, 2])
        self.assertTrue(state["activities"]["a"]["circuit_open"])
        self.assertEqual(self.call("retry", "retry-2", activity="a", reservation_id="r2",
                                   manifest=repair)["decision"], "defer")

    def test_mission_cap_is_cumulative_even_after_release(self):
        self.finish_failed()
        self.release_first()
        for name in ("r2", "r3", "r4"):
            self.assertEqual(reserve(self.journal, name, self.plan["mission_digest"], self.record,
                                     budget_plan(), NOW)["decision"], "held")
        repair = self.artifact("repair.txt", "repair")
        self.assertEqual(self.call("retry", "retry", activity="a", reservation_id="r2",
                                   manifest=repair)["reason"], "cumulative_mission_cap_exceeded")

    def test_security_failure_never_retries(self):
        self.flags["failure_kind"] = "guard_bypass"
        self.finish_failed()
        state = project(self.journal.read(), self.plan)
        self.assertTrue(state["activities"]["a"]["circuit_open"])

    def test_resource_and_quality_contracts_are_runtime_consumers(self):
        self.resource_free = 16
        self.assertEqual(self.call("reserve", "claim-a", activity="a", reservation_id="r1")["reason"],
                         "resource_gate_not_passed")
        self.resource_free = 20
        claim = self.claim()
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        self.quality_pass = False
        self.assertEqual(self.call("finish", "finish", activity="a", claim_id=claim,
                                   verdict="passed", manifest=self.proof)["reason"], "quality_gate_not_passed")
        self.quality_pass = True
        self.assertEqual(self.call("finish", "finish", activity="a", claim_id=claim,
                                   verdict="passed", manifest=self.proof)["decision"], "recorded")
        self.assertEqual(reserve(self.journal, "r2", self.plan["mission_digest"], self.record,
                                 budget_plan(), NOW)["decision"], "held")
        (self.root / "review.json").write_text("changed")
        self.assertEqual(self.call("reserve", "claim-b", activity="b", reservation_id="r2")["decision"], "reject")

    def pause(self):
        claim = self.claim()
        self.assertEqual(self.consume(claim)["decision"], "start_recorded")
        manifest = self.artifact("pause.json", "safe boundary")
        result = self.call("pause", "pause", activity="a", claim_id=claim, manifest=manifest)
        self.assertEqual(result["decision"], "paused", result)
        return claim, result["event_digest"]

    def test_same_attempt_resume_and_continuation_consumed_once(self):
        claim, boundary = self.pause()
        args = dict(activity="a", claim_id=claim, reservation_id="r1", boundary_digest=boundary)
        self.assertEqual(self.call("resume", "observe-resume", **args)["decision"], "resume")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: self.call("continue", "continue-"+str(i), **args), range(8)))
        self.assertEqual(sum(r["decision"] == "start_recorded" for r in results), 1, results)
        state = project(self.journal.read(), self.plan)["activities"]["a"]
        self.assertEqual(len(state["attempts"]), 1)
        self.assertEqual(state["continuations"], [boundary])
        self.assertEqual(self.call("continue", "other", **args)["decision"], "defer")

    def test_continuation_does_not_replenish_budget(self):
        claim, boundary = self.pause()
        self.record["quota"]["used_percent"] = self.record["budget"]["windows"][0]["used_percent"] = 11
        result = self.call("continue", "resume", activity="a", claim_id=claim,
                           reservation_id="r1", boundary_digest=boundary)
        self.assertEqual(result["reason"], "original_budget_consumed_or_window_changed")

    def test_continuation_revalidates_artifacts_and_stop(self):
        claim, boundary = self.pause()
        (self.root / "pause.json").write_text("changed")
        args = dict(activity="a", claim_id=claim, reservation_id="r1", boundary_digest=boundary)
        self.assertEqual(self.call("continue", "changed", **args)["decision"], "reject")
        (self.root / "pause.json").write_text("safe boundary")
        self.assertEqual(self.call("stop", "stop")["decision"], "stopped")
        self.assertEqual(self.call("continue", "stopped", **args)["decision"], "defer")

    def uncertain_claim(self):
        claim = self.claim()
        started = self.consume(claim)
        lost = self.call("uncertain", "lost", activity="a", claim_id=claim, verdict="uncertain")
        self.assertEqual(lost["decision"], "recorded")
        self.flags.update(reconciliation_verified=True, reconciled_start=started["event_digest"],
                          reconciled_failure=lost["event_digest"], reconciled_effect="none_proven")
        return claim, lost["event_digest"]

    def test_uncertainty_requires_bound_evidence_and_keeps_same_budget(self):
        claim, failure = self.uncertain_claim()
        proof = self.artifact("reconciled.json", "verified absence of effect")
        args = dict(activity="a", claim_id=claim, manifest=proof, verdict="no_effect")
        self.assertEqual(self.call("reconcile", "wrong", boundary_digest="e"*64, **args)["decision"], "reject")
        self.flags["reconciliation_verified"] = False
        self.assertEqual(self.call("reconcile", "unverified", boundary_digest=failure, **args)["decision"], "defer")
        self.flags["reconciliation_verified"] = True
        result = self.call("reconcile", "recover", boundary_digest=failure, **args)
        self.assertEqual(result["decision"], "paused", result)
        def must_not_observe(*args):
            self.fail("paused claim must retain original capacity")
        self.assertEqual(reconcile(self.journal, "r1", "release", must_not_observe, lambda: NOW)["reason"],
                         "claim_not_terminal")
        state = project(self.journal.read(), self.plan)
        self.assertEqual(len(state["failures"]), 1)
        resumed = self.call("continue", "continue-recovered", activity="a", claim_id=claim,
                            reservation_id="r1", boundary_digest=result["event_digest"])
        self.assertEqual(resumed["decision"], "start_recorded", resumed)
        second = self.call("uncertain", "lost-again", activity="a", claim_id=claim, verdict="uncertain")
        self.flags.update(reconciled_start=resumed["event_digest"], reconciled_failure=second["event_digest"])
        self.assertEqual(self.call("reconcile", "recover-again", boundary_digest=second["event_digest"],
                                   **args)["decision"], "defer")
        self.assertEqual(len(project(self.journal.read(), self.plan)["activities"]["a"]["attempts"]), 1)

    def test_observed_effect_never_repeats_and_requires_quality(self):
        claim, failure = self.uncertain_claim()
        self.flags["reconciled_effect"] = "observed"
        args = dict(activity="a", claim_id=claim, manifest=self.artifact("effect.json", "observed result"),
                    boundary_digest=failure)
        self.assertEqual(self.call("reconcile", "unsafe", verdict="no_effect", **args)["decision"], "defer")
        self.quality_pass = False
        self.assertEqual(self.call("reconcile", "bad-quality", verdict="passed", **args)["decision"], "defer")
        self.quality_pass = True
        self.assertEqual(self.call("reconcile", "accepted", verdict="passed", **args)["decision"], "recorded")
        self.assertEqual(self.consume(claim, "repeat")["decision"], "defer")
        self.release_first()
        state = project(self.journal.read(), self.plan)
        self.assertEqual(state["activities"]["a"]["state"], "passed")
        self.assertEqual(len(state["failures"]), 1)

    def test_security_or_stop_prevents_uncertain_continuation(self):
        self.flags["failure_kind"] = "guard_bypass"
        claim, failure = self.uncertain_claim()
        self.assertTrue(project(self.journal.read(), self.plan)["stopped"])
        self.assertEqual(self.call("reconcile", "unsafe", activity="a", claim_id=claim,
                                   manifest=self.proof, boundary_digest=failure,
                                   verdict="no_effect")["decision"], "defer")

    def test_failed_uncertain_effect_needs_explicit_terminal_reconciliation(self):
        self.flags["effect"] = "uncertain"
        claim = self.finish_failed()
        state = project(self.journal.read(), self.plan)["activities"]["a"]
        def must_not_observe(*args):
            self.fail("unreconciled failure must retain hold")
        self.assertEqual(reconcile(self.journal, "r1", "release", must_not_observe, lambda: NOW)["reason"],
                         "claim_not_terminal")
        self.flags.update(reconciliation_verified=True, reconciled_start=state["last_start"],
                          reconciled_failure=state["last_failure_digest"], reconciled_effect="observed")
        result = self.call("reconcile", "terminal", activity="a", claim_id=claim,
                           boundary_digest=state["last_failure_digest"], verdict="failed",
                           manifest=self.artifact("terminal.json", "reconciled terminal effect"))
        self.assertEqual(result["decision"], "recorded")
        self.release_first()

    def test_plan_change_and_cycle_rejected(self):
        changed = copy.deepcopy(self.plan)
        changed["activities"][0]["depends_on"] = ["b"]
        self.assertEqual(self.authority.apply(changed, "reserve", "changed", self.identity,
                                             activity="a", reservation_id="r1")["decision"], "reject")
        changed = copy.deepcopy(self.plan)
        changed["activities"][1]["depends_on"] = []
        self.assertEqual(self.authority.apply(changed, "reserve", "changed", self.identity,
                                             activity="a", reservation_id="r1")["decision"], "reject")
