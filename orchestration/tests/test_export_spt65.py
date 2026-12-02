import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT=Path(__file__).resolve().parents[2]/"scripts"/"export_spt65.py"
vs=importlib.util.spec_from_file_location("verify_spt65_export",SCRIPT.with_name("verify_spt65_export.py"))
v=importlib.util.module_from_spec(vs)
vs.loader.exec_module(v)
spec=importlib.util.spec_from_file_location("_export_spt65_fixture",SCRIPT)
m=importlib.util.module_from_spec(spec)
with patch.dict(sys.modules,{"verify_spt65_export":v}):
    spec.loader.exec_module(m)


class Spt65ExporterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.repo=self.root/"repo";self.repo.mkdir()
        self.dest=self.root/"export"
        self.binary=shutil.which("git")
        self.assertIsNotNone(self.binary)
        self.env={"PATH":os.defpath,"HOME":str(self.root),"GIT_CONFIG_NOSYSTEM":"1",
                  "GIT_CONFIG_GLOBAL":os.devnull,"GIT_AUTHOR_NAME":"Fixture",
                  "GIT_AUTHOR_EMAIL":"fixture@example.invalid","GIT_COMMITTER_NAME":"Fixture",
                  "GIT_COMMITTER_EMAIL":"fixture@example.invalid"}
        self.git("init","-q")
        (self.repo/"app.js").write_bytes(b"fixture")
        (self.repo/".env").write_bytes(b"excluded fixture")
        self.git("add","app.js",".env");self.git("commit","-qm","fixture")
        self.manifest={"source_commit":self.git("rev-parse","HEAD"),"source_tree":self.git("rev-parse","HEAD^{tree}"),
                       "files":[{"path":"app.js","mode":"100644","size":7,
                                 "git_blob":hashlib.sha1(b"blob 7\0fixture").hexdigest()}]}

    def git(self,*args):
        return subprocess.run([self.binary,"-C",str(self.repo),*args],env=self.env,
                              capture_output=True,check=True,timeout=10).stdout.decode().strip()

    def run_export(self):
        return m.export(self.binary,str(self.repo),str(self.dest),self.manifest)

    def test_exact_selected_export_without_history(self):
        result=self.run_export()
        self.assertEqual(result["status"],"EXPORTED_VERIFIED_BYTES")
        self.assertFalse(result["authorizes_execution"])
        self.assertFalse((self.dest/".env").exists())
        self.assertFalse((self.dest/".git").exists())
        self.assertEqual((self.dest/"app.js").read_bytes(),b"fixture")
        self.assertEqual(self.dest.stat().st_mode&0o777,0o700)
        with self.assertRaises(ValueError):
            self.run_export()

    def test_wrong_tree_or_blob_blocks_before_destination(self):
        original=self.manifest["source_tree"]
        self.manifest["source_tree"]="a"*40
        with self.assertRaises(ValueError):
            self.run_export()
        self.assertFalse(self.dest.exists())
        self.manifest["source_tree"]=original
        self.manifest["files"][0]["git_blob"]="b"*40
        with self.assertRaises(ValueError):
            self.run_export()
        self.assertFalse(self.dest.exists())

    def test_unexpected_path_and_existing_symlink_block(self):
        original=self.manifest["files"][0]["path"]
        self.manifest["files"][0]["path"]="../escape"
        with self.assertRaises(ValueError):
            self.run_export()
        self.assertFalse(self.dest.exists())
        self.manifest["files"][0]["path"]=original
        self.dest.symlink_to(self.repo)
        with self.assertRaises(ValueError):
            self.run_export()
        self.assertTrue(self.dest.is_symlink())
