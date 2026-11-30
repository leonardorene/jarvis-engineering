import concurrent.futures
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import jarvis_memory as jm


SCRIPT = Path(jm.__file__)


def write_in_process(vault, title, body):
    payload = {"kind": "decision", "title": title, "body": body, "source": "workspace instructions"}
    env = dict(os.environ, JARVIS_VAULT=str(vault))
    return subprocess.run([sys.executable, str(SCRIPT), "write", "--project", "Sinali"],
                          input=json.dumps(payload), text=True, capture_output=True, env=env, check=True)


class JarvisMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.vault = Path(self.temp.name) / "vault"
        (self.vault / "Jarvis").mkdir(parents=True)
        (self.vault / "Projects" / "Sinali").mkdir(parents=True)
        (self.vault / "Projects" / "Jarvis Orchestrator").mkdir(parents=True)
        (self.vault / "Jarvis" / "AGENTS.md").write_text("canonical rules", encoding="utf-8")
        (self.vault / "Jarvis" / "Active Context.md").write_text("identity shared", encoding="utf-8")
        (self.vault / "Projects" / "Sinali" / "Active Context.md").write_text("qa context active", encoding="utf-8")
        (self.vault / "Projects" / "Sinali" / "Project Memory.md").write_text(
            "## 2026-01-01 — Legacy Branch\ncenter_branch old baseline\n\n"
            "## 2026-02-01 — QA Contract\norigin/qa is shared target for checkout tests\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_workspace_detection_and_budgeted_bootstrap(self):
        project, folder = jm.project_docs_dir(Path("/repo/Sinali/backend/sinali-core--service"), self.vault)
        self.assertEqual(project, "Sinali")
        result = jm.bootstrap(Path("/repo/Sinali"), budget=600, vault=self.vault)
        self.assertIn("identity shared", result)
        self.assertIn("qa context active", result)
        self.assertLessEqual(jm.estimate_tokens(result), 610)

    def test_git_worktree_maps_source_checkout_for_cross_provider_bootstrap(self):
        temp = Path(self.temp.name); repo = temp / "jarvis-engineering"; repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "fixture@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Fixture"], check=True)
        (repo / "README.md").write_text("fixture")
        subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "fixture"], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/example/jarvis-engineering.git"], check=True)
        wt = temp / "traycer" / "random-worktree"; wt.parent.mkdir()
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "fixture-worktree", str(wt)], check=True)
        for provider in ("codex", "claude", "copilot", "traycer"):
            project, folder = jm.project_docs_dir(wt, self.vault)
            self.assertEqual((project, folder.name), ("Jarvis Orchestrator", "Jarvis Orchestrator"))
            self.assertIn("Project: Jarvis Orchestrator", jm.bootstrap(wt, budget=1000, vault=self.vault, provider=provider))

    def test_homonymous_untrusted_origin_does_not_select_private_project(self):
        repo = Path(self.temp.name) / 'unrelated'; repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), 'remote', 'add', 'origin', 'https://example.invalid/other/jarvis-engineering.git'], check=True)
        self.assertEqual(jm.project_docs_dir(repo, self.vault), (None, None))

    def test_automatic_memory_contract_is_opt_in_and_compact(self):
        cwd = Path("/repo/Sinali")
        self.assertNotIn("jarvis-memory:v1", jm.bootstrap(cwd, budget=1000, vault=self.vault))
        with patch.dict(os.environ, {"JARVIS_AUTO_PERSIST_ENABLED": "1"}):
            result = jm.bootstrap(cwd, budget=1000, vault=self.vault)
        self.assertIn("jarvis-memory:v1", result)
        self.assertLess(jm.estimate_tokens(jm.AUTO_PERSIST_CONTEXT), 180)

    def test_bootstrap_advertises_scoped_history_search(self):
        for cwd in (Path('/repo/Sinali'), Path('/repo/unknown')):
            result = jm.bootstrap(cwd, budget=1000, vault=self.vault)
            self.assertIn('search --cwd "$PWD" --budget 4000 "consulta"', result)
            self.assertIn('verify the scope before writing', result)

    def test_query_selectively_recovers_archive_sections(self):
        result = jm.search(Path("/repo/Sinali"), "origin target shared checkout", 1000, self.vault)
        self.assertIn("QA Contract", result)
        self.assertNotIn("Legacy Branch", result)

    def test_writer_deduplicates_concurrent_identical_entries(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: write_in_process(self.vault, "Use isolated QA worktree",
                                 "Use one issue-linked worktree for each Flutter change."), range(8)))
        results = [json.loads(item.stdout) for item in results]
        self.assertEqual(sum(1 for item in results if item["written"]), 1)
        self.assertEqual(sum(1 for item in results if item["duplicate"]), 7)
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("jarvis-id:"), 1)

    def test_distinct_concurrent_entries_are_preserved(self):
        def run(i):
            payload = {"kind": "learning", "title": f"Lesson {i}", "body": f"Reusable lesson {i}.", "source": "fixture"}
            env = dict(os.environ, JARVIS_VAULT=str(self.vault))
            return subprocess.run([sys.executable, str(SCRIPT), "write", "--project", "Sinali"],
                                  input=json.dumps(payload), text=True, capture_output=True, env=env, check=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(run, range(6)))
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("jarvis-id:"), 6)
        self.assertTrue(all(f"Lesson {i}" in text for i in range(6)))

    def test_secret_like_content_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "secret filter"):
            jm.write_memory("Sinali", "handoff", "Safe title", "password=EXAMPLE_PLACEHOLDER", "test", vault=self.vault)

    def test_provider_hooks_share_one_retrievable_context(self):
        write_in_process(self.vault, "Writer agent decision", "Persist this short decision for the next agent.")
        event = json.dumps({"cwd": "/repo/Sinali", "hook_event_name": "SessionStart"})
        for provider in ("claude", "codex"):
            env = dict(os.environ, JARVIS_VAULT=str(self.vault))
            result = subprocess.run([sys.executable, str(SCRIPT), provider + "-hook"], input=event,
                                    text=True, capture_output=True, env=env, check=True)
            payload = json.loads(result.stdout)
            self.assertIn("identity shared", payload["hookSpecificOutput"]["additionalContext"])
            self.assertIn("qa context active", payload["hookSpecificOutput"]["additionalContext"])
            self.assertIn("Writer agent decision", payload["hookSpecificOutput"]["additionalContext"])
            if provider == "codex":
                self.assertIn("Canonical Jarvis shared rules", payload["hookSpecificOutput"]["additionalContext"])
                self.assertIn("canonical rules", payload["hookSpecificOutput"]["additionalContext"])

    def _event(self, session_id="session-1", message=None, hook_event="Stop", **extra):
        return {"cwd": "/repo/Sinali", "session_id": session_id,
                "hook_event_name": hook_event, "last_assistant_message": message,
                **extra}

    def _marker(self, title="Shared decision", body="Keep the accepted contract reusable."):
        item = {"kind": "decision", "title": title, "body": body,
                "source": "test evidence", "status": "confirmed"}
        return "<!-- jarvis-memory:v1 " + json.dumps(item) + " -->"

    def test_stop_hook_persists_only_the_structured_marker(self):
        result = jm.handle_auto_event(self._event(message="Final answer.\n" + self._marker()),
                                      "stop", "claude", vault=self.vault,
                                      state_dir=Path(self.temp.name) / "state")
        self.assertEqual(result["written"], 1)
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertIn("Shared decision", text)
        self.assertNotIn("Final answer.", text)

    def test_no_learning_and_interrupt_do_not_create_memory_or_state(self):
        state = Path(self.temp.name) / "state"
        jm.handle_auto_event(self._event(message="2 + 2 = 4"), "stop", "codex",
                             vault=self.vault, state_dir=state)
        jm.handle_auto_event(self._event(message=None, hook_event="Interrupt"), "stop", "codex",
                             vault=self.vault, state_dir=state)
        self.assertFalse((self.vault / "Projects" / "Sinali" / "Knowledge Log.md").exists())
        self.assertFalse(state.exists())

    def test_repeated_stop_events_are_idempotent(self):
        state = Path(self.temp.name) / "state"
        event = self._event(message=self._marker())
        first = jm.handle_auto_event(event, "stop", "codex", vault=self.vault, state_dir=state)
        second = jm.handle_auto_event(event, "stop", "codex", vault=self.vault, state_dir=state)
        self.assertEqual(first["written"], 1)
        self.assertEqual(second["duplicates"], 1)
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 1)

    def test_concurrent_stop_events_preserve_distinct_entries(self):
        state = Path(self.temp.name) / "state"
        def run(i):
            event = self._event(session_id=f"session-{i}",
                                message=self._marker(f"Decision {i}", f"Reusable result {i}."))
            return jm.handle_auto_event(event, "stop", "codex", vault=self.vault, state_dir=state)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(run, range(6)))
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 6)
        self.assertTrue(all(f"Decision {i}" in text for i in range(6)))

    def test_slow_writes_in_distinct_sessions_do_not_convoy_on_the_queue_lock(self):
        # Deterministic stand-in for slow CI fsync: each write takes 4x LOCK_WAIT_SECONDS.
        state = Path(self.temp.name) / "state"
        def slow_writer(*args, **kwargs):
            time.sleep(jm.LOCK_WAIT_SECONDS * 4)
            return jm.write_memory(*args, **kwargs)
        def run(i):
            event = self._event(session_id=f"session-{i}",
                                message=self._marker(f"Decision {i}", f"Reusable result {i}."))
            return jm.handle_auto_event(event, "stop", "codex", vault=self.vault,
                                        state_dir=state, writer=slow_writer)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(run, range(3)))
        self.assertTrue(all(r["status"] == "persisted" for r in results), results)

    def test_lock_timeout_defers_without_raising_and_loses_nothing(self):
        state = Path(self.temp.name) / "state"
        log_lock = self.vault / "Projects" / "Sinali" / "Knowledge Log.md.lock"
        event = self._event(message=self._marker())
        with log_lock.open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            result = jm.handle_auto_event(event, "stop", "codex", vault=self.vault, state_dir=state)
        self.assertEqual((result["status"], result["pending"], result["failed"]), ("deferred", 1, 1))
        end = dict(event, hook_event_name="SessionEnd")
        jm.handle_auto_event(end, "session-end", "codex", vault=self.vault, state_dir=state)
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 1)

    def test_queue_lock_timeout_defers_instead_of_raising(self):
        state = Path(self.temp.name) / "state"
        (state / "pending").mkdir(parents=True)
        event = self._event(message=self._marker())
        key = jm.hashlib.sha256(b"session-1").hexdigest()[:24]
        with (state / f"queue-{key}.lock").open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            result = jm.handle_auto_event(event, "stop", "codex", vault=self.vault, state_dir=state)
        self.assertEqual((result["status"], result["pending"]), ("deferred", 1))

    def _queue(self, state, session, n):
        for i in range(n):
            jm.queue_memory(session, "Sinali", {"kind": "learning", "title": f"{session} item {i}",
                            "body": f"Body {session} {i}.", "source": "t", "status": "confirmed"}, state)

    def test_global_and_session_flush_race_preserves_dedups_and_counts(self):
        state = Path(self.temp.name) / "state"
        for s in ("a", "b", "c"):
            self._queue(state, s, 3)
        def slow(*args, **kwargs):
            time.sleep(0.01)
            return jm.write_memory(*args, **kwargs)
        calls = [lambda: jm.flush_pending(vault=self.vault, state_dir=state, writer=slow, max_items=100)] * 2 + \
                [lambda s=s: jm.flush_pending(s, self.vault, state, slow) for s in ("a", "b", "c")]
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            results = [f.result() for f in [pool.submit(c) for c in calls]]
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 9)
        self.assertEqual(sum(r["written"] for r in results), 9)
        self.assertEqual(sum(r["duplicates"] for r in results), 0)
        self.assertEqual(list((state / "pending").glob("*.json")), [])

    def test_global_flush_defers_items_of_a_session_whose_lock_is_held(self):
        state = Path(self.temp.name) / "state"
        self._queue(state, "a", 1)
        self._queue(state, "b", 1)
        key = jm.hashlib.sha256(b"a").hexdigest()[:24]
        with (state / f"queue-{key}.lock").open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            counts = jm.flush_pending(vault=self.vault, state_dir=state)
        self.assertEqual((counts["written"], counts["pending"], counts["failed"]), (1, 1, 0))
        self.assertEqual(jm.flush_pending(vault=self.vault, state_dir=state)["written"], 1)

    def test_directory_fsync_failure_keeps_the_item_pending_until_confirmed(self):
        state = Path(self.temp.name) / "state"
        self._queue(state, "a", 1)
        real, dir_calls = os.fsync, []
        def flaky(fd):
            if os.path.isdir(f"/proc/self/fd/{fd}") or jm.os.fstat(fd).st_mode & 0o170000 == 0o040000:
                dir_calls.append(fd)
                if len(dir_calls) == 1:
                    raise OSError("simulated directory fsync failure")
            return real(fd)
        with patch.object(jm.os, "fsync", flaky):
            first = jm.flush_pending(vault=self.vault, state_dir=state)
            self.assertEqual((first["written"], first["failed"], first["pending"]), (0, 1, 1))
            second = jm.flush_pending(vault=self.vault, state_dir=state)
        # entry is already visible in the log, so the retry takes the duplicate path and must still fsync the directory
        self.assertEqual((second["duplicates"], second["pending"]), (1, 0))
        self.assertEqual(len(dir_calls), 2)
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 1)

    def test_failure_between_replace_and_return_keeps_pending(self):
        state = Path(self.temp.name) / "state"
        self._queue(state, "a", 1)
        real = os.replace
        def boom(src, dst):
            real(src, dst)
            raise OSError("simulated crash right after replace")
        with patch.object(jm.os, "replace", boom):
            self.assertEqual(jm.flush_pending(vault=self.vault, state_dir=state)["pending"], 1)
        counts = jm.flush_pending(vault=self.vault, state_dir=state)
        self.assertEqual((counts["duplicates"], counts["pending"]), (1, 0))

    def test_real_processes_global_and_session_flush_race(self):
        state = Path(self.temp.name) / "state"
        for s in ("a", "b", "c", "d"):
            self._queue(state, s, 4)
        code = ("import sys,json,jarvis_memory as jm;from pathlib import Path;"
                "s=sys.argv[1] or None;print(json.dumps(jm.flush_pending(s,Path(sys.argv[2]),Path(sys.argv[3]),max_items=100)))")
        env = dict(os.environ, PYTHONPATH=str(SCRIPT.parent))
        procs = [subprocess.Popen([sys.executable, "-c", code, s, str(self.vault), str(state)],
                                  stdout=subprocess.PIPE, text=True, env=env)
                 for s in ["", "", "a", "b", "c", "d"]]
        results = [json.loads(p.communicate()[0]) for p in procs]
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 16)
        self.assertEqual(sum(r["written"] for r in results), 16)
        self.assertEqual(sum(r["duplicates"] for r in results), 0)
        self.assertEqual(list((state / "pending").glob("*.json")), [])

    def test_cli_write_queue_on_timeout_is_opt_in_and_never_claims_written(self):
        state = Path(self.temp.name) / "state"
        payload = json.dumps({"kind": "learning", "title": "Held", "body": "Body held.", "source": "t"})
        env = dict(os.environ, JARVIS_VAULT=str(self.vault), JARVIS_STATE_DIR=str(state))
        log_lock = self.vault / "Projects" / "Sinali" / "Knowledge Log.md.lock"
        with log_lock.open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            run = lambda *a: subprocess.run([sys.executable, str(SCRIPT), "write", "--project", "Sinali", *a],
                                            input=payload, text=True, capture_output=True, env=env)
            plain, deferred = run(), run("--queue-on-timeout")
        self.assertEqual(plain.returncode, 2)
        self.assertEqual(len(list((state / "pending").glob("*.json"))), 1)  # only the opt-in call queued
        self.assertEqual(deferred.returncode, 3)
        self.assertEqual(json.loads(deferred.stdout), {"written": False, "queued": True})
        counts = jm.flush_pending(vault=self.vault, state_dir=state)
        self.assertEqual(counts["written"], 1)
        self.assertIn("Held", (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text())

    def _cli_writers(self, n, fsync_delay=0.0, state=None):
        sc = Path(self.temp.name) / "sc"
        sc.mkdir(exist_ok=True)
        (sc / "sitecustomize.py").write_text(
            "import os,time\n_r=os.fsync\n"
            "def f(fd):\n time.sleep(%r); return _r(fd)\nos.fsync=f\n" % fsync_delay)
        env = dict(os.environ, JARVIS_VAULT=str(self.vault), PYTHONPATH=str(sc),
                   JARVIS_STATE_DIR=str(state or Path(self.temp.name) / "state"))
        start = time.monotonic()
        procs = []
        for i in range(n):
            payload = {"kind": "learning", "title": f"Stress {n}-{i}", "body": f"Stress body {n}-{i}.", "source": "t"}
            p = subprocess.Popen([sys.executable, str(SCRIPT), "write", "--project", "Sinali",
                                  "--queue-on-timeout"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 text=True, env=env)
            p.stdin.write(json.dumps(payload)); p.stdin.close()
            procs.append(p)
        codes = [(p.wait(), p.stdout.read()) for p in procs]
        log = self.vault / "Projects" / "Sinali" / "Knowledge Log.md"
        text = log.read_text() if log.exists() else ""
        out = {"n": n, "seconds": round(time.monotonic() - start, 2),
               "written": sum(c == 0 for c, _ in codes), "queued": sum(c == 3 for c, _ in codes),
               "failed": sum(c not in (0, 3) for c, _ in codes), "in_log": text.count("jarvis-id:"),
               "duplicates": text.count("jarvis-id:") - len({l for l in text.splitlines() if "jarvis-id:" in l})}
        print("STRESS", json.dumps(out))
        return out

    def test_cli_writers_6_12_24_with_fsync_latency(self):
        for n in (6, 12, 24):
            r = self._cli_writers(n, fsync_delay=0.02)
            self.assertEqual((r["failed"], r["queued"], r["written"], r["duplicates"]), (0, 0, n, 0), r)
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 42)

    def test_cli_timeout_is_reached_then_queue_recovers_everything(self):
        state = Path(self.temp.name) / "state2"
        log_lock = self.vault / "Projects" / "Sinali" / "Knowledge Log.md.lock"
        with log_lock.open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            r = self._cli_writers(3, state=state)
        self.assertEqual((r["queued"], r["written"], r["in_log"]), (3, 0, 0))
        self.assertGreaterEqual(r["seconds"], jm.CLI_LOCK_WAIT_SECONDS)
        counts = jm.flush_pending(vault=self.vault, state_dir=state)
        self.assertEqual((counts["written"], counts["duplicates"], counts["pending"]), (3, 0, 0))
        text = (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text()
        self.assertEqual(text.count("jarvis-id:"), 3)

    def test_timeout_policies_are_separate_and_hooks_keep_the_short_one(self):
        self.assertEqual((jm.LOCK_WAIT_SECONDS, jm.CLI_LOCK_WAIT_SECONDS), (0.4, 3.0))
        seen = []
        real = jm.exclusive_lock
        def spy(path, timeout=jm.LOCK_WAIT_SECONDS):
            seen.append(timeout)
            return real(path, timeout)
        with patch.object(jm, "exclusive_lock", spy):
            jm.write_memory("Sinali", "learning", "Default", "Body default.", "t", vault=self.vault)
            jm.write_memory("Sinali", "learning", "Explicit", "Body explicit.", "t", vault=self.vault,
                            lock_timeout=2.0)
            jm.handle_auto_event(self._event(message=self._marker()), "stop", "codex", vault=self.vault,
                                 state_dir=Path(self.temp.name) / "s3")
        self.assertEqual(seen[:2], [0.4, 2.0])
        self.assertTrue(all(t == 0.4 for t in seen[2:]))

    def test_session_end_retries_a_checkpoint_left_by_writer_failure(self):
        state = Path(self.temp.name) / "state"
        event = self._event(message=self._marker())
        calls = 0
        def fail_once(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise OSError("simulated writer failure")
            return jm.write_memory(*args, **kwargs)
        first = jm.handle_auto_event(event, "stop", "claude", vault=self.vault,
                                     state_dir=state, writer=fail_once)
        self.assertEqual(first["pending"], 1)
        end = self._event(message=None, hook_event="SessionEnd")
        result = jm.handle_auto_event(end, "session-end", "claude", vault=self.vault,
                                      state_dir=state)
        self.assertEqual(result["written"], 1)
        self.assertFalse(list((state / "pending").glob("*.json")))

    def test_writer_failure_is_nonblocking_and_never_requests_continuation(self):
        state = Path(self.temp.name) / "state"
        calls = 0
        def fail(*args, **kwargs):
            nonlocal calls
            calls += 1
            raise OSError("simulated writer failure")
        event = self._event(message=self._marker())
        result = jm.handle_auto_event(event, "stop", "codex", vault=self.vault,
                                      state_dir=state, writer=fail)
        output = jm.auto_hook_result("codex", "stop", result)
        self.assertEqual(calls, 1)
        self.assertEqual(output, {})
        self.assertNotIn("decision", output)
        self.assertEqual(result["pending"], 1)

    def test_active_stop_guard_does_not_repeat_extraction(self):
        state = Path(self.temp.name) / "state"
        result = jm.handle_auto_event(self._event(message=self._marker(), stop_hook_active=True),
                                      "stop", "claude", vault=self.vault, state_dir=state)
        self.assertEqual(result["status"], "loop-guard")
        self.assertFalse((self.vault / "Projects" / "Sinali" / "Knowledge Log.md").exists())

    def test_secret_or_malformed_markers_are_not_queued(self):
        state = Path(self.temp.name) / "state"
        secret = self._marker(body="password=EXAMPLE_PLACEHOLDER")
        malformed = "<!-- jarvis-memory:v1 {not-json} -->"
        for message in (secret, malformed, self._marker() + self._marker("Second")):
            jm.handle_auto_event(self._event(message=message), "stop", "codex",
                                 vault=self.vault, state_dir=state)
        self.assertFalse(state.exists())
        self.assertFalse((self.vault / "Projects" / "Sinali" / "Knowledge Log.md").exists())

    def test_session_end_uses_pending_queue_and_never_reads_transcript(self):
        state = Path(self.temp.name) / "state"
        event = self._event(message=self._marker())
        def fail(*args, **kwargs):
            raise OSError("defer")
        jm.handle_auto_event(event, "stop", "codex", vault=self.vault, state_dir=state, writer=fail)
        end = self._event(message=None, hook_event="SessionEnd", transcript_path="/missing/transcript")
        result = jm.handle_auto_event(end, "session-end", "codex", vault=self.vault, state_dir=state)
        self.assertEqual(result["written"], 1)
        self.assertIn("Shared decision", (self.vault / "Projects" / "Sinali" / "Knowledge Log.md").read_text())

    def test_next_start_recovers_a_checkpoint_left_by_an_interrupted_process(self):
        state = Path(self.temp.name) / "state"
        def fail(*args, **kwargs):
            raise OSError("simulated process interruption after queue")
        jm.handle_auto_event(self._event(message=self._marker()), "stop", "claude",
                             vault=self.vault, state_dir=state, writer=fail)
        start = self._event(message=None, hook_event="SessionStart")
        result = jm.handle_auto_event(start, "session-start", "codex",
                                      vault=self.vault, state_dir=state)
        self.assertEqual(result["written"], 1)
        self.assertFalse(list((state / "pending").glob("*.json")))

    def test_writer_lock_wait_is_bounded(self):
        lock_path = Path(self.temp.name) / "writer.lock"
        with lock_path.open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            start = time.monotonic()
            with self.assertRaises(TimeoutError):
                with jm.exclusive_lock(lock_path, timeout=0.05):
                    pass
            self.assertLess(time.monotonic() - start, 0.2)


class CliRegression(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / 'vault'
        self.project = self.vault / 'Projects' / 'Sinali'
        self.project.mkdir(parents=True)
        (self.vault / 'Jarvis').mkdir()
        (self.vault / 'Jarvis' / 'Active Context.md').write_text('fixture bootstrap')
        self.env = dict(os.environ, JARVIS_VAULT=str(self.vault), JARVIS_STATE_DIR=str(self.root / 'state'))
    def tearDown(self): self.tmp.cleanup()
    def call(self, provider, phase, message=None, **kw):
        event = dict(cwd='/repo/Sinali', session_id='test', hook_event_name={'stop':'Stop','session-end':'SessionEnd','start':'SessionStart'}[phase], last_assistant_message=message, **kw)
        cmd = [sys.executable, str(SCRIPT)] + ([provider+'-hook'] if phase == 'start' else ['auto-hook','--provider',provider,'--phase',phase])
        result = subprocess.run(cmd, input=json.dumps(event), text=True, capture_output=True, env=self.env, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)
        if phase == 'start': self.assertIn('fixture bootstrap', json.loads(result.stdout)['hookSpecificOutput']['additionalContext'])
        elif provider == 'codex' and phase == 'stop': self.assertEqual(json.loads(result.stdout), {})
        else: self.assertEqual(result.stdout, '')
        return result
    def marker(self, status='confirmed'):
        return '<!-- jarvis-memory:v1 '+json.dumps(dict(kind='decision', title='Case '+status, body='Evidence '+status, source='fixture', status=status))+' -->'
    def test_routing_and_empty_invalid_stop(self):
        for provider in ('codex','claude'):
            for phase in ('start','stop','session-end'):
                with self.subTest(provider=provider,phase=phase): self.call(provider,phase)
            self.call(provider,'stop','<!-- jarvis-memory:v1 {bad} -->')
        self.assertFalse((self.project/'Knowledge Log.md').exists())
    def test_statuses_dedup_and_loop_guard(self):
        for provider in ('codex','claude'):
            for status in ('confirmed','historical','inferred','proposed','blocked'):
                self.call(provider,'stop',self.marker(status))
                self.call(provider,'stop',self.marker(status))
        self.call('codex','stop',self.marker('loop'),stop_hook_active=True)
        log=(self.project/'Knowledge Log.md').read_text()
        self.assertEqual(log.count('jarvis-id:'),5)
        for status in ('confirmed','historical','inferred','proposed','blocked'):
            self.assertIn('status: '+status+';',log)
        self.assertNotIn('Case loop',log)
    def test_failed_writer_checkpoint_session_end_recovery(self):
        # A directory at the destination forces an actual filesystem writer failure.
        target=self.project/'Knowledge Log.md'
        target.mkdir()
        self.call('codex','stop',self.marker('proposed'))
        self.assertEqual(len(list((self.root/'state'/'pending').glob('*.json'))),1)
        target.rmdir()
        self.call('claude','session-end')
        self.assertIn('status: proposed;',target.read_text())
        self.assertEqual(len(list((self.root/'state'/'pending').glob('*.json'))),0)


if __name__ == "__main__":
    unittest.main()
