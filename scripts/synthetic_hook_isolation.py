#!/usr/bin/env python3
"""Run the actual checkout's memory handler against disposable synthetic inputs.

No provider executable, credentials, live hook config, network or active vault.
This is NOT native provider config isolation or native hook delivery evidence.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT = 2.0


def run():
    checks, timings = [], []
    def check(name, condition):
        checks.append({"name": name, "passed": bool(condition)})
        if not condition:
            raise AssertionError(name)
    with tempfile.TemporaryDirectory(prefix="jarvis-hook-fixture-") as tmp:
        root = Path(tmp)
        home, vault, state, cwd = (root / x for x in ("home", "vault", "state", "FixtureProject"))
        for path in (home, vault, cwd):
            path.mkdir(mode=0o700)
        (home / ".codex").mkdir(mode=0o700)
        (home / ".claude").mkdir(mode=0o700)
        project = vault / "Projects" / cwd.name
        project.mkdir(parents=True)
        (project / "Active Context.md").write_text("isolated synthetic context\n")
        handler = root / "jarvis_memory.py"
        shutil.copyfile(ROOT / "memory-core" / "jarvis_memory.py", handler)
        original = hashlib.sha256(handler.read_bytes()).hexdigest()
        env = {"HOME": str(home), "CODEX_HOME": str(home / ".codex"),
               "CLAUDE_CONFIG_DIR": str(home / ".claude"),
               "JARVIS_VAULT": str(vault), "JARVIS_STATE_DIR": str(state),
               "JARVIS_AUTO_PERSIST_ENABLED": "1", "PYTHONDONTWRITEBYTECODE": "1",
               "PATH": os.defpath, "LANG": "C", "PYTHONUTF8": "1",
               "TMPDIR": str(root)}
        log = project / "Knowledge Log.md"
        def invoke(provider, phase, payload, *, state_override=None):
            args = [sys.executable, "-I", str(handler)]
            args += [provider + "-hook"] if phase == "session-start" else [
                "auto-hook", "--provider", provider, "--phase", phase]
            local_env = dict(env)
            if state_override is not None:
                local_env["JARVIS_STATE_DIR"] = str(state_override)
            start = time.monotonic()
            result = subprocess.run(args, input=payload, text=True, capture_output=True,
                                    cwd=cwd, env=local_env, timeout=TIMEOUT, shell=False)
            timings.append(round((time.monotonic()-start)*1000, 2))
            return result
        def event(provider, name="Stop", **extra):
            return {"session_id":"fixture-session-"+provider, "cwd":str(cwd),
                    "hook_event_name":name, "stop_hook_active":False,
                    ("prompt_id" if provider=="claude" else "turn_id"):"fixture-turn-1",
                    **extra}
        def marker(title):
            return "<!-- jarvis-memory:v1 " + json.dumps({
                "kind":"learning","title":title,"body":"Synthetic reusable fact.",
                "source":"fixture","status":"confirmed"}) + " -->"
        def count():
            return log.read_text().count("jarvis-id:") if log.exists() else 0
        for provider in ("claude","codex"):
            start = invoke(provider,"session-start",json.dumps(event(provider,"SessionStart")))
            check(provider+":startup_context",start.returncode==0 and
                  "isolated synthetic context" in json.loads(start.stdout)["hookSpecificOutput"]["additionalContext"])
            previous = count()
            payload = event(provider,last_assistant_message="DO_NOT_PERSIST_RAW_MESSAGE\n"+marker(provider+" fixture"))
            result = invoke(provider,"stop",json.dumps(payload))
            check(provider+":stop_persists_marker_only",result.returncode==0 and count()==previous+1
                  and "DO_NOT_PERSIST_RAW_MESSAGE" not in log.read_text()
                  and "fixture-turn-1" not in log.read_text())
            check(provider+":stop_output_contract",result.stdout.strip()==("{}" if provider=="codex" else ""))
            invoke(provider,"stop",json.dumps(payload))
            check(provider+":memory_content_dedup",count()==previous+1)
            loop = dict(payload,stop_hook_active=True,last_assistant_message=marker("loop "+provider))
            invoke(provider,"stop",json.dumps(loop))
            check(provider+":loop_guard_no_write",count()==previous+1)
            # Same turn, different content: old memory handler dedup is not event dedup.
            invoke(provider,"stop",json.dumps(dict(payload,last_assistant_message=marker("second "+provider))))
            check(provider+":same_turn_distinct_memory_content",count()==previous+2)
            for malformed in ("", "{", json.dumps({"hook_event_name":"Stop","last_assistant_message":marker("missing")})):
                res = invoke(provider,"stop",malformed)
                check(provider+":invalid_stop_"+str(len(checks)),res.returncode==0 and count()==previous+2)
            bad_state = root / ("state-file-"+provider)
            bad_state.write_text("not a directory")
            res = invoke(provider,"stop",json.dumps(dict(payload,last_assistant_message=marker("failed "+provider))),state_override=bad_state)
            check(provider+":persistence_failure_no_false_entry",res.returncode==0 and count()==previous+2
                  and bad_state.read_text()=="not a directory")
            end = invoke(provider,"session-end",json.dumps(event(provider,"SessionEnd")))
            check(provider+":session_end",end.returncode==0 and count()==previous+2)
        check("pending_queue_empty",not list((state/"pending").glob("*.json")))
        check("fixture_home_no_credentials_or_config",not any(p.is_file() for p in home.rglob("*")))
        check("handler_unchanged",original==hashlib.sha256(handler.read_bytes()).hexdigest())
        check("normal_invocations_below_two_seconds",all(t<TIMEOUT*1000 for t in timings))
        # Exercise the runner's hard timeout separately; not a claim that the
        # provider or handler has a guaranteed native deadline.
        try:
            subprocess.run([sys.executable,"-I","-c","import time; time.sleep(5)"],
                           cwd=cwd,env=env,capture_output=True,timeout=0.2,shell=False)
        except subprocess.TimeoutExpired:
            check("fixture_runner_timeout_enforced",True)
        else:
            check("fixture_runner_timeout_enforced",False)
    return {"status":"PASS_OFFLINE","checks":checks,"check_count":len(checks),
            "max_handler_ms":max(timings),"handler_invocations":len(timings),
            "native_isolation_proven":False,"native_hook_delivery_proven":False,
            "authorizes_execution":False,"provider_turns":0}


if __name__ == "__main__":
    try:
        print(json.dumps(run(),indent=2))
    except (AssertionError,subprocess.TimeoutExpired,ValueError,OSError) as exc:
        print(json.dumps({"status":"FAIL","reason":str(exc),"native_isolation_proven":False,
                          "authorizes_execution":False}))
        raise SystemExit(1)
