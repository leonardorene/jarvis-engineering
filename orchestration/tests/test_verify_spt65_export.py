import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[2]/"scripts"/"verify_spt65_export.py"
spec=importlib.util.spec_from_file_location("_verify_spt65_export_fixture",SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Spt65ExportTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        raw=b"fixture"
        (self.root/"app.js").write_bytes(raw)
        self.manifest={"source_commit":"a"*40,"source_tree":"b"*40,
                       "files":[{"path":"app.js","mode":"100644","size":len(raw),
                                 "git_blob":hashlib.sha1(b"blob 7\0"+raw).hexdigest()}]}

    def test_exact_export(self):
        result=m.verify(str(self.root),self.manifest)
        self.assertEqual(result["status"],"PASS_EXPORT_BYTES")
        self.assertFalse(result["secret_absence_verified"])
        self.assertFalse(result["authorizes_execution"])

    def test_extra_missing_or_changed_path(self):
        extra=self.root/".env";extra.write_text("fixture")
        with self.assertRaises(ValueError):
            m.verify(str(self.root),self.manifest)
        extra.unlink()
        path=self.root/"app.js";path.write_text("altered")
        with self.assertRaises(ValueError):
            m.verify(str(self.root),self.manifest)
        path.unlink()
        with self.assertRaises(ValueError):
            m.verify(str(self.root),self.manifest)

    def test_symlink_and_git_directory_rejected(self):
        path=self.root/"app.js";path.unlink()
        path.symlink_to("/dev/null")
        with self.assertRaises(ValueError):
            m.verify(str(self.root),self.manifest)
        path.unlink();path.write_text("fixture")
        (self.root/".git").mkdir()
        with self.assertRaises(ValueError):
            m.verify(str(self.root),self.manifest)
