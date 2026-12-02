import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[2]/"scripts"/"canary_supervisor.py"
spec=importlib.util.spec_from_file_location("_jarvis_canary_supervisor",SCRIPT)
s=importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


class CanarySupervisorTests(unittest.TestCase):
    def test_normal_exit_and_nonzero_exit(self):
        ok=s.supervise([sys.executable,"-c","pass"],timeout=5,grace=0.05)
        self.assertEqual(ok["status"],"COMPLETED",ok)
        self.assertTrue(ok["group_quiescent"])
        self.assertFalse(ok["containment_proven"])
        self.assertFalse(ok["authorizes_execution"])
        bad=s.supervise([sys.executable,"-c","raise SystemExit(7)"],timeout=5,grace=0.05)
        self.assertEqual(bad["status"],"BLOCKED",bad)
        self.assertEqual(bad["command_returncode"],7)
        self.assertTrue(bad["group_quiescent"])

    def test_timeout_terminates_shell_grandchild(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker=Path(tmp)/"pid"
            r=s.supervise(["/bin/sh","-c",'sleep 300 & echo $! > "$1"; wait',
                           "fixture",str(marker)],timeout=1.5,grace=0.15)
            self.assertTrue(marker.exists(),"fixture never launched grandchild")
            self.assertTrue(r["timed_out"],r)
            self.assertEqual(r["status"],"BLOCKED")
            self.assertTrue(r["group_quiescent"],r)
            self.assertEqual(r["launch_attempts"],1)
            pid=int(marker.read_text())
            ps=subprocess.run(["/bin/ps","-o","stat=","-p",str(pid)],
                              capture_output=True,text=True,timeout=2)
            self.assertTrue(not ps.stdout.strip() or ps.stdout.strip().startswith("Z"),ps.stdout)

    def test_residual_after_command_exit_is_cleaned_but_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker=Path(tmp)/"pid"
            r=s.supervise(["/bin/sh","-c",'sleep 300 </dev/null >/dev/null 2>&1 & echo $! > "$1"; exit 0',
                           "fixture",str(marker)],timeout=5,grace=0.15)
            self.assertTrue(marker.exists())
            self.assertEqual(r["status"],"BLOCKED",r)
            self.assertEqual(r["reason"],"residual_group_members_after_command_exit")
            self.assertTrue(r["group_quiescent"],r)

    def test_sigterm_ignored_escalates_to_kill(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker=Path(tmp)/"ready"
            r=s.supervise([sys.executable,"-c",
                          "import signal,time,pathlib,sys;signal.signal(signal.SIGTERM,signal.SIG_IGN);pathlib.Path(sys.argv[1]).touch();time.sleep(300)",str(marker)],
                          timeout=1.5,grace=0.15)
            self.assertTrue(marker.exists())
            self.assertTrue(r["timed_out"])
            self.assertTrue(r["group_quiescent"],r)

    def test_launch_failure_and_invalid_limits(self):
        r=s.supervise(["/nonexistent/jarvis-fixture-command"],timeout=5,grace=0.05)
        self.assertEqual(r["status"],"BLOCKED",r)
        self.assertEqual(r["launch_attempts"],1)
        for t in (0,61,float("nan")):
            with self.assertRaises(ValueError):
                s.supervise([sys.executable,"-c","pass"],timeout=t)
