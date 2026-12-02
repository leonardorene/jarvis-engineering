import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "claude_canary_tools.py"

def load_canary_tools():
    spec = importlib.util.spec_from_file_location("_jarvis_canary_tools_fixture", SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError("canary tools loader unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

c = load_canary_tools()


class CanaryToolsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name).resolve()
        self.root=Path(c.prepare(self.parent)["root"])
        self.payload={"hook_event_name":"Stop","session_id":"private-session",
                      "prompt_id":"private-prompt","last_assistant_message":"private-text",
                      "cwd":"/private/path","transcript_path":"/private/transcript",
                      "stop_hook_active":False}

    def emit(self,payload):
        return c.capture(self.root,json.dumps(payload).encode())

    def test_import_does_not_mutate_discovery_path(self):
        before = list(sys.path)
        module = load_canary_tools()
        self.assertEqual(sys.path, before)
        self.assertEqual(module.PHASES, c.PHASES)

    def test_prepare_only_new_paths_and_explicit_empty_mcp(self):
        other=Path(c.prepare(self.parent)["root"])
        self.assertNotEqual(self.root,other)
        self.assertEqual(json.loads((self.root/"mcp-empty.json").read_text()),{"mcpServers":{}})
        self.assertEqual(set(json.loads((self.root/"settings.json").read_text())["hooks"]),set(c.PHASES))
        self.assertEqual((self.root/"capture.key").stat().st_mode&0o777,0o600)

    def test_repeated_events_preserved_not_authorized(self):
        a=self.emit(self.payload)
        b=self.emit(dict(self.payload,stop_hook_active=True))
        self.assertEqual(a["turn_group_digest"],b["turn_group_digest"])
        self.assertFalse(a["occurrence_verified"])
        self.assertFalse(b["journal_write_allowed"])
        raw=(self.root/"out/events.ndjson").read_text()
        self.assertEqual(len(raw.splitlines()),2)
        self.assertNotIn("private-",raw)
        self.assertNotIn("/private/",raw)
        self.assertNotIn("event_key",raw)

    def test_missing_prompt_and_malformed_payload(self):
        p=dict(self.payload);del p["prompt_id"]
        self.assertFalse(self.emit(p)["prompt_id_present"])
        for raw in (b"{",b"[]",b"x"*(c.MAX_INPUT+1),b'{"hook_event_name":"Stop"}'):
            with self.assertRaises(ValueError):
                c.capture(self.root,raw)
        self.assertEqual(len((self.root/"out/events.ndjson").read_text().splitlines()),1)

    def test_symlink_capture_file_rejected(self):
        path=self.root/"out/events.ndjson"
        path.unlink()
        external=self.parent/"sentinel";external.write_text("unchanged")
        path.symlink_to(external)
        with self.assertRaises(OSError):
            self.emit(self.payload)
        self.assertEqual(external.read_text(),"unchanged")

    def test_inventory_metadata_and_compare(self):
        home=self.parent/"fakehome";home.mkdir()
        (home/".claude").mkdir()
        settings=home/".claude/settings.json";settings.write_text("{}")
        token=home/".claude/private-token";token.write_text("DO_NOT_READ")
        (home/".claude/link").symlink_to(self.parent)
        before=c.inventory(self.root,home)
        token.write_text("different length")
        after=c.inventory(self.root,home)
        delta=c.compare(before,after)
        self.assertTrue(delta["active_hashes_equal"])
        self.assertEqual(len(delta["changed"]),1)
        self.assertNotIn("private-token",str(before))
        self.assertNotIn("DO_NOT_READ",str(before))
        self.assertFalse(delta["complete_effect_audit"])

    def test_fixed_categories_hide_arbitrary_names_and_report_changes(self):
        home=self.parent/"classified-home";home.mkdir()
        claude=home/".claude";claude.mkdir()
        sessions=claude/"sessions";sessions.mkdir()
        secret=sessions/"private-session-id";secret.write_text("before")
        unknown=claude/"private-account-name";unknown.write_text("before")
        before=c.inventory(self.root,home)
        secret.write_text("after longer")
        unknown.write_text("after longer")
        after=c.inventory(self.root,home)
        delta=c.compare(before,after)
        self.assertEqual(delta["changes_by_category"][".claude/sessions"]["changed"],1)
        self.assertEqual(delta["changes_by_category"]["other"]["changed"],1)
        self.assertNotIn("private-session-id",str(after))
        self.assertNotIn("private-account-name",str(delta))
        self.assertFalse(delta["classification_is_authorization"])

    def test_legacy_metadata_upgrade_does_not_create_false_diff(self):
        home=self.parent/"legacy-home";home.mkdir()
        (home/".claude").mkdir()
        (home/".claude.json").write_text("{}")
        after=c.inventory(self.root,home)
        before={**after,"entries":{k:{x:y for x,y in v.items() if x!="category"}
                                  for k,v in after["entries"].items()}}
        self.assertEqual(c.compare(before,after)["changed"],[])
        self.assertEqual(c.compare(before,before)["changes_by_category"],{})
        empty={**before,"entries":{}}
        delta=c.compare(before,empty)
        self.assertEqual(delta["changes_by_category"]["unclassified_legacy"]["removed"],len(before["entries"]))

    def test_unknown_category_not_echoed(self):
        row={"kind":"file","mtime_ns":1,"size":1,"category":"private-name"}
        before={"entries":{},"active_hashes":{},"pending_count":0}
        after={**before,"entries":{"fixture":row}}
        delta=c.compare(before,after)
        self.assertEqual(delta["changes_by_category"],{"other":{"added":1,"removed":0,"changed":0}})
        self.assertNotIn("private-name",str(delta))
