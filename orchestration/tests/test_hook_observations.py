from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import test_continuity_authority
from continuity_authority import digest,project
from hook_observations import observe,KIND
from test_native_budget import NOW

class HookObservationTests(unittest.TestCase):
    def setUp(self):
        f=test_continuity_authority.AuthorityTests()
        self.addCleanup(f.doCleanups);f.setUp();self.f=f
        claim=f.claim()
        self.assertEqual(f.consume(claim)["decision"],"start_recorded")
        state=project(f.journal.read(),f.plan)
        self.binding={"mission_id":f.plan["mission_id"],"plan_digest":digest(f.plan),
                      "activity":"a","claim_id":claim,"attempt":1,"round":1,
                      "identity_digest":digest(f.identity),"start_digest":state["activities"]["a"]["last_start"],
                      "provider":"codex","session_digest":"d"*64,"manifest":f.proof}
        self.event={"source":"trusted_offline_fixture","event_key":"e"*64,
                    "session_digest":"d"*64,"provider":"codex","phase":"Stop","observed_at":NOW.isoformat()}
    def record(self):
        r=observe(self.f.journal,self.f.plan,self.binding,self.event,self.f.root,NOW)
        self.assertFalse(r["authorizes_execution"])
        self.assertFalse(r["changes_mission_state"])
        return r
    def test_stop_is_observation_and_replay_not_transition(self):
        before=project(self.f.journal.read(),self.f.plan)
        self.assertEqual(self.record()["status"],"RECORDED")
        self.assertTrue(self.record()["replayed"])
        self.assertEqual(before,project(self.f.journal.read(),self.f.plan))
        self.assertEqual(sum(r["kind"]==KIND for r in self.f.journal.read()),1)
    def test_conflicting_replay(self):
        self.assertEqual(self.record()["status"],"RECORDED")
        self.event["phase"]="SessionEnd"
        self.assertEqual(self.record()["reason"],"hook_occurrence_identity_conflict")
    def test_distinct_occurrences_do_not_collapse(self):
        self.assertEqual(self.record()["status"],"RECORDED")
        self.event["event_key"]="f"*64
        self.assertEqual(self.record()["status"],"RECORDED")
        self.assertEqual(sum(r["kind"]==KIND for r in self.f.journal.read()),2)
    def test_no_native_source_promotion_or_raw_message(self):
        self.event["source"]="native"
        self.assertEqual(self.record()["status"],"BLOCKED")
        self.event["source"]="trusted_offline_fixture"
        self.event["last_assistant_message"]="untrusted"
        self.assertEqual(self.record()["status"],"BLOCKED")
    def test_stale_claim_start_or_session(self):
        self.binding["start_digest"]="c"*64
        self.assertEqual(self.record()["reason"],"no_matching_current_claim")
        self.event["session_digest"]="a"*64
        self.assertEqual(self.record()["status"],"BLOCKED")
    def test_tampered_binding_evidence(self):
        (self.f.root/"result.txt").write_text("drift")
        self.assertEqual(self.record()["status"],"BLOCKED")
    def test_stopped_mission_cannot_add_new_claim_observation(self):
        self.assertEqual(self.f.call("stop","stop")["decision"],"stopped")
        self.assertEqual(self.record()["reason"],"no_matching_current_claim")
