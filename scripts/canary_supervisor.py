#!/usr/bin/env python3
"""Bounded POSIX process-group supervisor for an explicitly authorized command.

A private guardian remains the group leader until cleanup; no shell, retry,
or provider authorization is performed here. New sessions/process groups can
escape this mechanism. This is not a sandbox or a full process-tree audit.
"""
import argparse
import errno
import json
import math
import os
from pathlib import Path
import select
import signal
import stat
import subprocess
import sys
import time


def _worker(fd, argv):
    # Keep the leader alive even after the command has exited, so the parent
    # can safely signal the group before reaping the guardian.
    try:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, shell=False)
        result = {"returncode": child.wait()}
    except OSError:
        result = {"launch_failed": True}
    try:
        os.write(fd, (json.dumps(result) + "\n").encode("ascii"))
    finally:
        os.close(fd)
    while True:
        signal.pause()


def _members(pgid):
    """Return live group members only, without names/arguments. Zombies cannot run."""
    result = subprocess.run(["/bin/ps", "-axo", "pid=,pgid=,stat="],
                            capture_output=True, text=True, timeout=2, check=True)
    live = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) != 3:
            raise ValueError("unrecognized_process_table")
        pid, group, status = fields
        if int(group) == pgid and not status.startswith("Z"):
            live.append(int(pid))
    return live


def _signal_group(pgid, sig):
    """Signal the unreaped leader's group, verifying Darwin's zombie-only EPERM.

    EPERM is never ignored when live membership is present or unknown.
    Call only while the guardian has not been reaped. Final quiescence and
    reaping remain separate mandatory checks in supervise().
    """
    try:
        os.killpg(pgid, sig)
        return True
    except ProcessLookupError:
        return True
    except OSError as exc:
        if exc.errno != errno.EPERM:
            return False
        try:
            return not _members(pgid)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False


def supervise(argv, *, timeout=60.0, grace=3.0, stdout=None, stderr=None):
    """Exactly one command. Return a conservative result, not a launch permit."""
    if (not isinstance(argv, (list, tuple)) or not argv
            or not all(isinstance(x, str) and "\x00" not in x for x in argv)
            or not argv[0] or not isinstance(timeout, (float, int))
            or not math.isfinite(timeout) or not 0 < timeout <= 60
            or not isinstance(grace, (float, int))
            or not math.isfinite(grace) or not 0 <= grace <= 3):
        raise ValueError("invalid_supervisor_request")
    out = {"status": "BLOCKED", "reason": "unknown", "command_returncode": None,
           "timed_out": False, "group_quiescent": False, "launch_attempts": 0,
           "authorizes_execution": False, "containment_proven": False}
    readfd, writefd = os.pipe()
    guardian = None
    result = None
    interrupted = False
    try:
        out["launch_attempts"] = 1
        guardian = subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).resolve()), "_worker",
             str(writefd), *argv],
            pass_fds=(writefd,), start_new_session=True, shell=False,
            stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
        os.close(writefd)
        writefd = None
        ready, _, _ = select.select([readfd], [], [], timeout)
        if not ready:
            out.update(timed_out=True, reason="command_timeout")
        else:
            raw = os.read(readfd, 1024)
            result = json.loads(raw)
            if (not isinstance(result, dict) or set(result) != {"returncode"}
                    or type(result["returncode"]) is not int):
                out["reason"] = "command_launch_or_protocol_failed"
            else:
                out["command_returncode"] = result["returncode"]
                live = _members(guardian.pid)
                if any(pid != guardian.pid for pid in live):
                    out["reason"] = "residual_group_members_after_command_exit"
                elif result["returncode"] != 0:
                    out["reason"] = "command_failed"
                else:
                    out["reason"] = "command_completed"
    except KeyboardInterrupt:
        interrupted = True
        out["reason"] = "interrupted"
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        out["reason"] = "supervisor_or_observation_failed"
    finally:
        if writefd is not None:
            os.close(writefd)
        os.close(readfd)
        if guardian is not None:
            # Do not poll/wait the guardian before signalling: retaining the
            # unreaped leader protects the group identity during cleanup.
            clean = True
            if out["reason"] != "command_completed":
                clean = _signal_group(guardian.pid, signal.SIGTERM) and clean
                time.sleep(grace)
            clean = _signal_group(guardian.pid, signal.SIGKILL) and clean
            try:
                guardian.wait(timeout=3)
                deadline = time.monotonic() + 2
                while True:
                    live = _members(guardian.pid)
                    if not live or time.monotonic() >= deadline:
                        break
                    time.sleep(0.05)
                out["group_quiescent"] = clean and not live
            except (OSError, ValueError, subprocess.SubprocessError):
                out["group_quiescent"] = False
            if not out["group_quiescent"]:
                out["reason"] = "group_cleanup_unverified"
    if (not interrupted and out["reason"] == "command_completed"
            and out["group_quiescent"]):
        out["status"] = "COMPLETED"
    return out


def open_private_output(path):
    """Only new files in a canonical private owned parent; never overwrite."""
    p = Path(path)
    if not p.is_absolute() or p.parent.resolve() != p.parent:
        raise ValueError("canonical_output_path_required")
    st = p.parent.stat()
    if st.st_uid != os.geteuid() or not stat.S_ISDIR(st.st_mode) or st.st_mode & 0o077:
        raise ValueError("private_output_parent_required")
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    return os.fdopen(fd, "wb")


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "_worker":
        _worker(int(sys.argv[2]), sys.argv[3:])
        return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--child-stdout")
    parser.add_argument("--child-stderr")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command
    if not command or command[0] != "--":
        parser.error("explicit -- followed by command required")
    if bool(args.child_stdout) != bool(args.child_stderr):
        parser.error("both child output paths required when redirecting")
    if args.child_stdout:
        # Refuse preexisting output rather than replacing earlier evidence.
        # If the second open fails, preserve the first empty file; no launch.
        try:
            with open_private_output(args.child_stdout) as child_out:
                with open_private_output(args.child_stderr) as child_err:
                    out = supervise(command[1:], timeout=args.timeout,
                                    stdout=child_out, stderr=child_err)
        except (OSError, ValueError):
            print(json.dumps({"status":"BLOCKED","reason":"output_preparation_or_supervision_failed",
                              "authorizes_execution":False}))
            return 1
    else:
        try:
            out = supervise(command[1:], timeout=args.timeout)
        except ValueError:
            parser.error("invalid supervisor request")
    # With both paths, stdout contains only the supervisor summary. Child
    # streams may contain private data; local private storage is not redaction.
    print(json.dumps(out, sort_keys=True))
    return 0 if out["status"] == "COMPLETED" else 124 if out["timed_out"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
