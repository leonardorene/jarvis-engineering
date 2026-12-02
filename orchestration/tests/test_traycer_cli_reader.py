import json
from pathlib import Path
import subprocess
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from traycer_cli_reader import collect, read
import test_traycer_shadow

class CliReaderTests(unittest.TestCase):
    def setUp(self):
        self.now = test_traycer_shadow.NOW
        fixture = test_traycer_shadow.TraycerShadowTests().capture()
        self.data = {"list-harness-models": {"models": [{"id":"gpt-6.2-sol",
                     "reasoningEfforts":["medium","high","max","ultra"],"fastModeAvailable":True}]},
                     "list-profiles":fixture["profiles"],"profile-rate-limits":fixture["rate_limits"]}
        self.calls=[]
        self.binary="/fixture/bin/traycer"
    def runner(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        raw=json.dumps({"type":"result","status":"ok","data":self.data[argv[2]],
                        "timestamp":self.now.isoformat()}).encode()+b"\n"
        return subprocess.CompletedProcess(argv,0,raw,b"")
    def capture(self):
        r=collect(self.binary,"codex",runner=self.runner,clock=lambda:self.now)
        self.assertFalse(r["authorizes_execution"])
        self.assertFalse(r["dispatch_attempted"])
        return r
    def test_allowlisted_reads_and_native_efforts(self):
        r=self.capture()
        self.assertEqual(r["status"],"SHADOW_PARTIAL",r)
        self.assertEqual(len(self.calls),3)
        self.assertEqual(r["observation"]["windows"]["weekly"]["used_percent"],81)
        self.assertEqual(r["observation"]["models"][0]["native_reasoning"],["medium","high","max","ultra"])
        self.assertNotIn("valid_until",r["observation"])
        self.assertEqual(self.calls[-1][0], [self.binary,"agent","profile-rate-limits","codex","--profile","ambient","--json"])
        for argv,kw in self.calls:
            self.assertFalse(kw["shell"])
        self.assertTrue(all(len(x["stdout_sha256"])==64 for x in r["reads"]))
    def test_mutation_or_unknown_harness_never_invoked(self):
        for query in ("create","monitor","send","stop","role claim"):
            with self.assertRaises(ValueError):
                read(self.binary,query,"codex",runner=self.runner,clock=lambda:self.now)
        self.assertEqual(collect(self.binary,"--help",runner=self.runner)["status"],"BLOCKED")
        self.assertEqual(self.calls,[])
    def test_unknown_model_metadata_blocks(self):
        self.data["list-harness-models"]["models"][0]["reasoningEfforts"]=["unexpected"]
        self.assertEqual(self.capture()["status"],"BLOCKED")
    def test_cli_failure_no_retry(self):
        def failure(*args,**kw):
            self.calls.append(args)
            raise subprocess.TimeoutExpired(args[0],20)
        r=collect(self.binary,"codex",runner=failure,clock=lambda:self.now)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertEqual(len(self.calls),1)
    def test_raw_output_and_stderr_not_returned(self):
        def failure(argv,**kw):
            return subprocess.CompletedProcess(argv,1,b"private value",b"secret")
        r=collect(self.binary,"codex",runner=failure,clock=lambda:self.now)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertNotIn("private value",str(r))
        self.assertNotIn("secret",str(r))
    def test_ndjson_and_timestamp_fail_closed(self):
        for raw in (b'{}\n{}\n', b'{"type":"result","status":"ok","data":{},"timestamp":"2000-01-01T00:00:00Z"}'):
            with self.assertRaises(ValueError):
                read(self.binary,"models","codex",runner=lambda argv,**kw:subprocess.CompletedProcess(argv,0,raw,b""),clock=lambda:self.now)
