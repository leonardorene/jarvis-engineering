import errno
import importlib.util
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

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

    def test_zombie_only_group_eperm_regression(self):
        # Exercise a real unreaped group leader, then reproduce the observed
        # Darwin signal error on Linux too. Never signal a reaped PID.
        leader=subprocess.Popen([sys.executable,"-c","pass"],start_new_session=True)
        try:
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                ps=subprocess.run(["/bin/ps","-o","stat=","-p",str(leader.pid)],
                                  capture_output=True,text=True,timeout=2)
                if ps.stdout.strip().startswith("Z"):
                    break
                time.sleep(0.02)
            else:
                self.fail("fixture leader did not become a zombie")
            self.assertEqual(s._members(leader.pid),[])
            with patch.object(s.os,"killpg",side_effect=PermissionError(errno.EPERM,"fixture")) as kill:
                for sig in (signal.SIGTERM,signal.SIGKILL):
                    self.assertTrue(s._signal_group(leader.pid,sig))
                self.assertEqual(kill.call_count,2)
        finally:
            try:
                leader.wait(timeout=2)
            except subprocess.TimeoutExpired:
                leader.kill()
                leader.wait(timeout=2)

    def test_eperm_live_or_unverified_members_remains_failure(self):
        with patch.object(s.os,"killpg",side_effect=PermissionError(errno.EPERM,"fixture")):
            with patch.object(s,"_members",return_value=[456]):
                self.assertFalse(s._signal_group(123,signal.SIGKILL))
            for error in (OSError("fixture"),ValueError("fixture"),subprocess.TimeoutExpired("ps",2)):
                with patch.object(s,"_members",side_effect=error):
                    self.assertFalse(s._signal_group(123,signal.SIGKILL))

    def test_other_signal_errors_not_reclassified(self):
        with patch.object(s.os,"killpg",side_effect=OSError(errno.EINVAL,"fixture")):
            with patch.object(s,"_members",return_value=[]) as members:
                self.assertFalse(s._signal_group(123,signal.SIGKILL))
                members.assert_not_called()

    def test_eperm_after_term_preserves_original_exit_status(self):
        # Let real TERM/KILL operate, but reproduce EPERM when a signal
        # targets an already non-runnable group. The final wait and ps
        # checks must still run through the ordinary supervision path.
        real_killpg=os.killpg
        calls=[]
        def darwin_like(pgid,sig):
            if not s._members(pgid):
                calls.append(sig)
                raise PermissionError(errno.EPERM,"fixture")
            return real_killpg(pgid,sig)
        with patch.object(s.os,"killpg",side_effect=darwin_like):
            result=s.supervise([sys.executable,"-c","raise SystemExit(3)"],timeout=5,grace=0.3)
        self.assertEqual(result["status"],"BLOCKED",result)
        self.assertEqual(result["reason"],"command_failed",result)
        self.assertEqual(result["command_returncode"],3)
        self.assertTrue(result["group_quiescent"],result)
        self.assertEqual(result["launch_attempts"],1)
        # Scheduler timing need not produce the injected error here;
        # the zombie-only unit regression above forces that branch.

    def test_cli_separates_child_streams_from_supervisor_json(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            out,err=root/"child.out",root/"child.err"
            result=subprocess.run([sys.executable,str(SCRIPT),"--timeout","5",
                                   "--child-stdout",str(out),"--child-stderr",str(err),
                                   "--",sys.executable,"-c",
                                   "import sys; print('child output'); print('child error',file=sys.stderr)"],
                                  capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"],"COMPLETED")
            self.assertEqual(out.read_text().strip(),"child output")
            self.assertEqual(err.read_text().strip(),"child error")
            self.assertEqual(out.stat().st_mode&0o777,0o600)
            self.assertEqual(err.stat().st_mode&0o777,0o600)

    def test_existing_child_output_blocks_without_launch(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            out,err,marker=root/"out",root/"err",root/"executed"
            err.write_text("preserve")
            result=subprocess.run([sys.executable,str(SCRIPT),"--timeout","5",
                                   "--child-stdout",str(out),"--child-stderr",str(err),
                                   "--",sys.executable,"-c",
                                   "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()",str(marker)],
                                  capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,1)
            self.assertEqual(json.loads(result.stdout)["status"],"BLOCKED")
            self.assertEqual(err.read_text(),"preserve")
            self.assertFalse(marker.exists())
