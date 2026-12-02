import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[2]/"scripts"/"prepare_spt65_env.py"
spec=importlib.util.spec_from_file_location("_spt65_env_fixture",SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Spt65EnvTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.source=self.root/"source";self.source.mkdir()
        self.pg="postgres:16-alpine@sha256:"+"a"*64
        self.node="node:20-bookworm@sha256:"+"b"*64

    def test_exclusive_private_env_no_secret_in_result(self):
        dest=self.root/"pilot.env"
        result=m.prepare(str(dest),str(self.source),self.pg,self.node)
        self.assertFalse(result["authorizes_execution"])
        self.assertEqual(dest.stat().st_mode&0o777,0o600)
        values=dict(line.split("=",1) for line in dest.read_text().splitlines())
        self.assertEqual(len(values["PILOT_DB_PASSWORD"]),64)
        self.assertNotIn(values["PILOT_DB_PASSWORD"],str(result))
        before=dest.read_bytes()
        with self.assertRaises(FileExistsError):
            m.prepare(str(dest),str(self.source),self.pg,self.node)
        self.assertEqual(dest.read_bytes(),before)

    def test_refuse_unpinned_or_wrong_image(self):
        for pg,node in (("postgres:16-alpine",self.node),(self.node,self.pg)):
            with self.assertRaises(ValueError):
                m.render(str(self.source),pg,node)

    def test_no_source_env_or_secret_output_in_source(self):
        (self.source/".env").write_text("fixture")
        with self.assertRaises(ValueError):
            m.render(str(self.source),self.pg,self.node)
        (self.source/".env").unlink()
        self.source.chmod(0o700)
        with self.assertRaises(ValueError):
            m.prepare(str(self.source/"pilot.env"),str(self.source),self.pg,self.node)

    def test_observed_digest_only_postgres_and_node_arm64_reference(self):
        pg="postgres@sha256:20edbde7749f822887a1a022ad526fde0a47d6b2be9a8364433605cf65099416"
        node="node:20-alpine@sha256:d63c387675b0ec5d7ef0c15b03691ac9f82803a8b30c87de3ce8a16960831cbc"
        values=m.render(str(self.source),pg,node)
        self.assertEqual(values["PILOT_POSTGRES_IMAGE"],pg)
        self.assertEqual(values["PILOT_NODE_IMAGE"],node)
        for bad in ("postgres:15@sha256:"+"a"*64,"node:200@sha256:"+"a"*64):
            with self.assertRaises(ValueError):
                m.render(str(self.source),bad,node)
