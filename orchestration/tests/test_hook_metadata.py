import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hook_metadata import project_metadata

class HookMetadataTests(unittest.TestCase):
    def setUp(self):
        self.secret=b"x"*32
        self.payload={"session_id":"private-session","turn_id":"private-turn","hook_event_name":"Stop",
                      "last_assistant_message":"private-message","cwd":"/private/path","stop_hook_active":False}
    def test_metadata_only_and_no_authority(self):
        out=project_metadata("codex",self.payload,self.secret)
        self.assertEqual(out["status"],"GROUP_ONLY")
        self.assertFalse(out["occurrence_verified"])
        self.assertFalse(out["journal_write_allowed"])
        self.assertFalse(out["authorizes_execution"])
        self.assertNotIn("private-",str(out))
        self.assertNotIn("/private/path",str(out))
        self.assertNotIn("event_key",out)
    def test_same_turn_loop_is_ambiguous_not_occurrence(self):
        a=project_metadata("codex",self.payload,self.secret)
        b=project_metadata("codex",dict(self.payload,stop_hook_active=True),self.secret)
        self.assertEqual(a["turn_group_digest"],b["turn_group_digest"])
        self.assertTrue(b["stop_hook_active"])
        self.assertFalse(b["occurrence_verified"])
    def test_provider_session_and_turn_are_bound(self):
        a=project_metadata("codex",self.payload,self.secret)
        for p in (dict(self.payload,session_id="other"),dict(self.payload,turn_id="other")):
            self.assertNotEqual(a["turn_group_digest"],project_metadata("codex",p,self.secret)["turn_group_digest"])
        self.assertNotEqual(a["turn_group_digest"],project_metadata("claude",dict(self.payload,prompt_id="private-turn"),self.secret)["turn_group_digest"])
        self.assertNotEqual(a["session_digest"],project_metadata("codex",self.payload,b"z"*32)["session_digest"])
    def test_missing_turn_not_invented(self):
        out=project_metadata("claude",self.payload,self.secret)
        self.assertEqual(out["status"],"SESSION_ONLY")
        self.assertIsNone(out["turn_group_digest"])
        self.assertEqual(project_metadata("codex",dict(self.payload,session_id=None),self.secret)["status"],"BLOCKED")
        self.assertEqual(project_metadata("codex",self.payload,b"weak")["status"],"BLOCKED")
