import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import pilot_scope as p


class PilotScopeTests(unittest.TestCase):
    def test_exact_addition(self):
        base={"route.js":{"mode":"100644","oid":"a"*40}}
        candidate={**base,"test.js":{"mode":"100644","oid":"b"*40}}
        result=p.compare(base,candidate,["test.js"])
        self.assertEqual(result["status"],"PASS_TRACKED_SCOPE")
        self.assertFalse(result["authorizes_execution"])
        self.assertFalse(result["transient_effects_verified"])

    def test_production_edit_and_symlink_block(self):
        base={"route.js":{"mode":"100644","oid":"a"*40}}
        candidate={"route.js":{"mode":"100644","oid":"b"*40},
                   "test.js":{"mode":"120000","oid":"c"*40}}
        result=p.compare(base,candidate,["test.js"])
        self.assertEqual(result["status"],"BLOCKED")
        self.assertIn("tracked_modification",result["reasons"])
        self.assertIn("unexpected_file_mode",result["reasons"])

    def test_tree_parser_exact_nul_and_paths(self):
        row=b"100644 blob "+b"a"*40+b"\ttest with spaces.js\0"
        self.assertIn("test with spaces.js",p.parse_tree(row))
        for raw in (row[:-1],row+row,b"100644 blob "+b"a"*40+b"\t../escape\0"):
            with self.assertRaises(ValueError):
                p.parse_tree(raw)

    def test_real_git_tree_comparison(self):
        binary=shutil.which("git")
        self.assertIsNotNone(binary)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            env={"PATH":os.defpath,"HOME":str(root),"GIT_CONFIG_NOSYSTEM":"1",
                 "GIT_CONFIG_GLOBAL":os.devnull,"GIT_AUTHOR_NAME":"Fixture",
                 "GIT_AUTHOR_EMAIL":"fixture@example.invalid","GIT_COMMITTER_NAME":"Fixture",
                 "GIT_COMMITTER_EMAIL":"fixture@example.invalid"}
            def git(*args):
                return subprocess.run([binary,"-C",str(root),*args],env=env,
                                      capture_output=True,check=True,timeout=10).stdout.decode().strip()
            git("init","-q")
            (root/"route.js").write_text("base")
            git("add","route.js");git("commit","-qm","base")
            base=git("rev-parse","HEAD")
            (root/"test.js").write_text("test")
            git("add","test.js");git("commit","-qm","test")
            candidate=git("rev-parse","HEAD")
            self.assertEqual(p.inspect(binary,str(root),base,candidate,["test.js"])["status"],"PASS_TRACKED_SCOPE")
            (root/"route.js").write_text("changed")
            git("add","route.js");git("commit","-qm","out of scope")
            self.assertEqual(p.inspect(binary,str(root),base,git("rev-parse","HEAD"),["test.js"])["status"],"BLOCKED")
            self.assertEqual(p.inspect(binary,str(root),"HEAD",candidate,["test.js"])["status"],"BLOCKED")

    def test_policy_allows_only_exact_regular_changes(self):
        base={"app.dart":{"mode":"100644","oid":"a"*40},"service.dart":{"mode":"100644","oid":"b"*40}}
        candidate={**base,"app.dart":{"mode":"100644","oid":"c"*40},"test.dart":{"mode":"100644","oid":"d"*40}}
        policy={"allowed_additions":["test.dart"],"required_additions":["test.dart"],
                "allowed_modifications":["app.dart"],"required_modifications":["app.dart"]}
        result=p.compare_policy(base,candidate,policy)
        self.assertEqual(result["status"],"PASS_TRACKED_SCOPE")
        self.assertFalse(result["acceptance_verified"])
        candidate["service.dart"]={"mode":"100644","oid":"e"*40}
        self.assertEqual(p.compare_policy(base,candidate,policy)["status"],"BLOCKED")

    def test_policy_optional_changes_and_required_missing(self):
        base={"app.dart":{"mode":"100644","oid":"a"*40},"other.dart":{"mode":"100644","oid":"b"*40}}
        candidate={**base,"app.dart":{"mode":"100644","oid":"c"*40}}
        policy={"allowed_additions":["test.dart"],"required_additions":[],
                "allowed_modifications":["app.dart","other.dart"],"required_modifications":["app.dart"]}
        self.assertEqual(p.compare_policy(base,candidate,policy)["status"],"PASS_TRACKED_SCOPE")
        policy["required_additions"]=["test.dart"]
        self.assertEqual(p.compare_policy(base,candidate,policy)["status"],"BLOCKED")

    def test_policy_rejects_deletion_mode_change_and_noop(self):
        base={"app.dart":{"mode":"100644","oid":"a"*40},"other.dart":{"mode":"100644","oid":"b"*40}}
        policy={"allowed_additions":[],"required_additions":[],
                "allowed_modifications":["app.dart"],"required_modifications":[]}
        for candidate in (base,{"app.dart":base["app.dart"]},
                          {**base,"app.dart":{"mode":"100755","oid":"a"*40}}):
            self.assertEqual(p.compare_policy(base,candidate,policy)["status"],"BLOCKED")

    def test_policy_rejects_inconsistent_paths(self):
        base={"app.dart":{"mode":"100644","oid":"a"*40}}
        policy={"allowed_additions":["app.dart"],"required_additions":[],
                "allowed_modifications":[],"required_modifications":[]}
        with self.assertRaises(ValueError):
            p.compare_policy(base,base,policy)
        policy["allowed_additions"]=["../escape"]
        with self.assertRaises(ValueError):
            p.compare_policy(base,base,policy)
