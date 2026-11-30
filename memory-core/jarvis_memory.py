#!/usr/bin/env python3
"""Provider-neutral Jarvis context bootstrap and curated memory writer."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path


DEFAULT_VAULT = Path(os.environ.get("JARVIS_VAULT", str(Path.home() / "Documents" / "Obsidian Vault")))
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_BUDGET = 10_000
TOKEN_CHARS = 4
KINDS = {"decision", "learning", "blocker", "handoff"}
LOCK_WAIT_SECONDS = 0.4  # automatic hooks: must stay short, they block the agent
CLI_LOCK_WAIT_SECONDS = 3.0  # explicit CLI writes: a caller can wait and retries are costlier
MAX_MARKER_SCAN = 12_000
CLI_SESSION = "cli-write"
MAX_PENDING_PER_FLUSH = 10
MAX_PENDING_PER_SESSION_END = 100
MEMORY_MARKER_RE = re.compile(r"<!--\s*jarvis-memory:v1\s+(\{.*?\})\s*-->", re.DOTALL)
AUTO_PERSIST_CONTEXT = """Follow Jarvis/AGENTS.md. For reusable knowledge whose subject matches the mapped workspace, append exactly one final marker: <!-- jarvis-memory:v1 {\"kind\":\"learning\",\"title\":\"short title\",\"body\":\"concise fact\",\"source\":\"evidence\",\"status\":\"confirmed\"} -->. Kinds: decision, learning, blocker, handoff. Status: confirmed, historical, inferred, proposed, blocked. For no reusable knowledge, omit it. For another subject or unmapped workspace, verify scope before CLI write fallback; do not emit a marker or duplicate an item. Never include secrets, personal data, transcripts or full logs. Stop persists without another model call."""
SEARCH_CONTEXT = 'For relevant history, run: python3 "$HOME/.agents/jarvis-memory/jarvis_memory.py" search --cwd "$PWD" --budget 4000 "consulta". The current workspace selects the project; verify the scope before writing.'
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(password|passwd|api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*\S+"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{12,}"),
]
STOP_WORDS = {
    "para", "com", "uma", "que", "por", "the", "and", "from", "this", "that",
    "when", "where", "what", "how", "into", "from", "about", "with", "does",
    "have", "will", "would", "should", "could", "were", "been", "their", "them",
    "sinali", "jarvis", "project", "memory", "context", "sobre", "como", "onde",
}


def project_docs_dir(cwd: Path, vault: Path = DEFAULT_VAULT) -> tuple[str | None, Path | None]:
    """Find a matching project by workspace ancestry or a linked Git worktree's source checkout."""
    root = vault / "Projects"
    if not root.is_dir():
        return None, None
    folders = [p for p in root.iterdir() if p.is_dir()]
    ancestors = [cwd.resolve(), *cwd.resolve().parents]
    aliases = {"sinali-core--service": "Sinali", "sinali-payment--service": "Sinali",
               "sinali-support--service": "Sinali", "sinali": "Sinali",
               "jarvis-engineering": "Jarvis Orchestrator", "jarvis-orchestrator": "Jarvis Orchestrator"}
    def match(name: str):
        resolved = aliases.get(name.casefold(), name)
        norm = re.sub(r"[^a-z0-9]", "", resolved.casefold())
        return next((folder for folder in folders if re.sub(r"[^a-z0-9]", "", folder.name.casefold()) == norm), None)
    for ancestor in ancestors:
        folder = match(ancestor.name)
        if folder:
            return folder.name, folder
    try:
        common = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--git-common-dir"], capture_output=True, text=True, timeout=2, check=True).stdout.strip()
        common_dir = Path(common)
        if not common_dir.is_absolute(): common_dir = (cwd / common_dir).resolve()
        if common_dir.name == '.git':
            for ancestor in (common_dir.parent, *common_dir.parent.parents):
                folder = match(ancestor.name)
                if folder: return folder.name, folder
    except (OSError, subprocess.SubprocessError):
        pass
    return None, None


def extract_sections(path: Path) -> list[tuple[str, str]]:
    if not path.is_file():
        return []
    raw = path.read_text(encoding="utf-8", errors="replace")
    sections: list[tuple[str, str]] = []
    title, body = "(inicio)", []
    for line in raw.splitlines():
        if line.startswith("## "):
            if body:
                sections.append((title, "\n".join(body).strip()))
            title, body = line[3:].strip(), []
        else:
            body.append(line)
    if body:
        sections.append((title, "\n".join(body).strip()))
    return sections


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[\w-]{3,}", text.casefold()) if w not in STOP_WORDS]


def estimate_tokens(text: str) -> int:
    return (len(text) + TOKEN_CHARS - 1) // TOKEN_CHARS


def bootstrap(cwd: Path, budget: int = DEFAULT_BUDGET, query: str | None = None,
              vault: Path = DEFAULT_VAULT, provider: str | None = None) -> str:
    if budget < 500:
        raise ValueError("budget must be at least 500 tokens")
    project, project_dir = project_docs_dir(cwd, vault)
    blocks: list[tuple[str, str]] = []
    if provider == "codex":
        shared_rules = vault / "Jarvis" / "AGENTS.md"
        if shared_rules.is_file():
            blocks.append(("Canonical Jarvis shared rules", shared_rules.read_text(encoding="utf-8").strip()))
    if os.environ.get("JARVIS_AUTO_PERSIST_ENABLED") == "1":
        blocks.append(("Automatic curated memory handoff", AUTO_PERSIST_CONTEXT))
    blocks.append(("Selective history", SEARCH_CONTEXT))
    identity = vault / "Jarvis" / "Active Context.md"
    if identity.is_file():
        blocks.append(("Shared identity and collaboration", identity.read_text(encoding="utf-8").strip()))
    active = project_dir / "Active Context.md" if project_dir else None
    if active and active.is_file():
        blocks.append((f"Active project context: {project}", active.read_text(encoding="utf-8").strip()))
    elif project:
        blocks.append((f"Project: {project}", "No active context note yet; inspect current workspace instructions and canonical sources."))
    else:
        blocks.append(("Workspace", "No Obsidian project mapping found. Use workspace instructions and source files as current truth."))

    if project_dir:
        history_paths = [project_dir / "Knowledge Log.md", project_dir / "Project Memory.md"]
        candidates: list[tuple[int, str, str]] = []
        if query:
            qwords = set(tokens(query))
            for hist in history_paths:
                for title, content in extract_sections(hist):
                    words = tokens(title + " " + content)
                    score = sum(3 if w in set(tokens(title)) else 1 for w in qwords if w in words)
                    if score:
                        candidates.append((score, title, content))
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            for score, title, content in candidates[:8]:
                blocks.append((f"Relevant historical note ({score}): {title}", content))
        else:
            log = project_dir / "Knowledge Log.md"
            for title, content in extract_sections(log)[-2:]:
                blocks.append((f"Recent knowledge: {title}", content))

    result = [f"# Jarvis context bootstrap\nWorkspace: {cwd.resolve()}\nProject: {project or 'unmapped'}\nBudget: {budget} tokens (approximate)\n"]
    used = estimate_tokens(result[0])
    for title, content in blocks:
        part = f"\n## {title}\n{content}\n"
        remaining = budget - used
        if remaining <= 0:
            break
        if estimate_tokens(part) > remaining:
            part = part[: remaining * TOKEN_CHARS]
            if not part.endswith("\n"):
                part += "\n[truncated to the configured context budget]\n"
        result.append(part)
        used += estimate_tokens(part)
    return "".join(result)


def hook_output(provider: str) -> None:
    event = json.load(sys.stdin)
    try:
        handle_auto_event(event, "session-start", provider)
    except Exception:
        pass
    cwd = Path(event.get("cwd") or os.getcwd())
    budget = int(os.environ.get("JARVIS_CONTEXT_BUDGET", str(DEFAULT_BUDGET)))
    text = bootstrap(cwd, budget=budget, provider=provider)
    if provider == "claude":
        output = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    else:
        output = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    json.dump(output, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


@contextmanager
def exclusive_lock(path: Path, timeout: float = LOCK_WAIT_SECONDS):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a", encoding="utf-8") as lock:
        os.chmod(path, 0o600)
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("timed out waiting for Jarvis memory lock")
                time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def validate_memory_item(project: str, kind: str, title: str, body: str,
                         source: str, status: str = "confirmed") -> dict[str, str]:
    if kind not in KINDS:
        raise ValueError("invalid memory kind")
    if not all(isinstance(value, str) for value in (project, title, body, source, status)):
        raise ValueError("memory fields must be strings")
    item = {"project": project.strip(), "kind": kind, "title": title.strip(),
            "body": body.strip(), "source": source.strip(), "status": status.strip()}
    if len(item["body"]) > 6000:
        raise ValueError("entry exceeds 6000 characters")
    if len(item["title"]) > 200 or len(item["source"]) > 500:
        raise ValueError("title or source exceeds the memory limit")
    if not all(item[key] for key in ("project", "title", "body", "source", "status")):
        raise ValueError("title, body, and source are required")
    for pattern in SECRET_PATTERNS:
        if pattern.search("\n".join(item.values())):
            raise ValueError("entry rejected by secret filter")
    return item


def memory_digest(project: str, kind: str, title: str, body: str) -> str:
    value = "\0".join((project.casefold(), kind, title.strip(), body.strip()))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:20]


def extract_memory_marker(message: str | None) -> dict[str, str] | None:
    if not isinstance(message, str) or not message:
        return None
    tail = message[-MAX_MARKER_SCAN:]
    matches = list(MEMORY_MARKER_RE.finditer(tail))
    if len(matches) != 1 or tail[matches[0].end():].strip():
        return None
    try:
        item = json.loads(matches[0].group(1))
    except json.JSONDecodeError:
        return None
    if not isinstance(item, dict) or set(item) != {"kind", "title", "body", "source", "status"}:
        return None
    if not all(isinstance(item[key], str) for key in item):
        return None
    return item


def default_state_dir() -> Path:
    return Path(os.environ.get("JARVIS_STATE_DIR", "~/.agents/jarvis-memory/state")).expanduser()


def queue_memory(session_id: str, project: str, item: dict[str, str], state_dir: Path) -> None:
    validated = validate_memory_item(project, item["kind"], item["title"],
                                     item["body"], item["source"], item["status"])
    session_key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
    entry_key = memory_digest(validated["project"], validated["kind"],
                              validated["title"], validated["body"])
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(state_dir, 0o700)
    pending = state_dir / "pending"
    pending.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(pending, 0o700)
    payload = {"session_key": session_key, "project": validated["project"],
               "kind": validated["kind"], "title": validated["title"],
               "body": validated["body"], "source": validated["source"],
               "status": validated["status"]}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    fd, temp_name = tempfile.mkstemp(prefix=".pending-", dir=pending)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, pending / f"{session_key}-{entry_key}.json")
        dir_fd = os.open(pending, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def flush_pending(session_id: str | None = None, vault: Path = DEFAULT_VAULT,
                  state_dir: Path | None = None, writer= None,
                  max_items: int = MAX_PENDING_PER_FLUSH) -> dict[str, int]:
    state_dir = state_dir or default_state_dir()
    pending = state_dir / "pending"
    counts = {"written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    if not pending.is_dir():
        return counts
    writer = writer or write_memory
    session_key = (hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
                   if session_id else None)
    # Every item is processed under its own session's lock, for global and per-session flushes alike,
    # so SessionStart, Stop and SessionEnd never handle the same item concurrently.
    processed = 0
    for path in sorted(pending.glob(f"{session_key}-*.json") if session_key else pending.glob("*.json")):
        if processed >= max_items:
            break
        processed += 1
        try:
            with exclusive_lock(state_dir / f"queue-{path.name.split('-', 1)[0]}.lock"):
                if not path.exists():  # flushed by another process while we waited
                    continue
                payload = json.loads(path.read_text(encoding="utf-8"))
                if session_key and payload.get("session_key") != session_key:
                    continue
                validated = validate_memory_item(payload["project"], payload["kind"],
                                                 payload["title"], payload["body"],
                                                 payload["source"], payload["status"])
                try:
                    result = writer(validated["project"], validated["kind"], validated["title"],
                                    validated["body"], validated["source"], vault=vault,
                                    status=validated["status"])
                    counts["duplicates" if result.get("duplicate") else "written"] += 1
                    path.unlink(missing_ok=True)  # only after the writer confirmed durability
                except Exception:
                    counts["failed"] += 1
        except TimeoutError:
            pass  # session lock busy: item stays queued and the next flush retries it
        except Exception:
            counts["failed"] += 1
    counts["pending"] = sum(1 for _ in pending.glob("*.json"))
    return counts


def handle_auto_event(event: dict, phase: str, provider: str, vault: Path = DEFAULT_VAULT,
                      state_dir: Path | None = None, writer=None) -> dict[str, int | str]:
    state_dir = state_dir or default_state_dir()
    if provider not in {"codex", "claude"}:
        return {"status": "unsupported-provider", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    if phase == "session-start":
        counts = flush_pending(vault=vault, state_dir=state_dir, writer=writer)
        return {"status": "recovered" if counts["written"] else "startup", **counts}
    session_id = event.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return {"status": "missing-session", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    if phase == "session-end":
        if event.get("hook_event_name") != "SessionEnd":
            return {"status": "unsupported-event", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
        counts = flush_pending(session_id, vault, state_dir, writer,
                               max_items=MAX_PENDING_PER_SESSION_END)
        return {"status": "flushed", **counts}
    if phase != "stop" or event.get("hook_event_name") != "Stop":
        return {"status": "unsupported-event", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    if event.get("stop_hook_active") is True:
        return {"status": "loop-guard", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    item = extract_memory_marker(event.get("last_assistant_message"))
    if item is None:
        return {"status": "no-marker", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    project, _ = project_docs_dir(Path(event.get("cwd") or os.getcwd()), vault)
    if project is None:
        return {"status": "unmapped-project", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    try:
        validate_memory_item(project, item["kind"], item["title"], item["body"],
                             item["source"], item["status"])
    except ValueError:
        return {"status": "rejected", "written": 0, "duplicates": 0, "failed": 0, "pending": 0}
    queue_memory(session_id, project, item, state_dir)
    counts = flush_pending(session_id, vault, state_dir, writer)
    return {"status": "persisted" if counts["written"] or counts["duplicates"] else "deferred", **counts}


def auto_hook_result(provider: str, phase: str, result: dict | None = None) -> dict | None:
    # Codex Stop requires JSON on stdout; an empty object does not continue the turn.
    if provider == "codex" and phase == "stop":
        return {}
    return None


def auto_hook_output(provider: str, phase: str, event: dict, vault: Path = DEFAULT_VAULT,
                     state_dir: Path | None = None) -> dict | None:
    try:
        handle_auto_event(event, phase, provider, vault=vault, state_dir=state_dir)
    except Exception:
        pass
    return auto_hook_result(provider, phase)


def auto_hook(provider: str, phase: str) -> None:
    try:
        event = json.load(sys.stdin)
    except Exception:
        event = {}
    result = auto_hook_output(provider, phase, event)
    if result is not None:
        json.dump(result, sys.stdout)
        sys.stdout.write("\n")


def write_memory(project: str, kind: str, title: str, body: str, source: str,
                 vault: Path = DEFAULT_VAULT, status: str = "confirmed",
                 lock_timeout: float = LOCK_WAIT_SECONDS) -> dict[str, str | bool]:
    item = validate_memory_item(project, kind, title, body, source, status)
    project, kind = item["project"], item["kind"]
    title, body, source, status = item["title"], item["body"], item["source"], item["status"]
    projects = vault / "Projects"
    matches = [p for p in projects.iterdir() if p.is_dir() and p.name.casefold() == project.casefold()]
    if len(matches) != 1:
        raise ValueError("project must match one existing Obsidian Projects directory")
    target = matches[0] / "Knowledge Log.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = memory_digest(project, kind, title, body)
    marker = f"<!-- jarvis-id:{digest} -->"
    entry = (f"\n## {date.today().isoformat()} — {title.strip()}\n"
             f"- Type: {kind}; status: {status}; source: {source.strip()}\n"
             f"{body.strip()}\n{marker}\n")
    lock_path = target.with_name(target.name + ".lock")
    with exclusive_lock(lock_path, lock_timeout):
        old = target.read_bytes() if target.exists() else b"# Curated Jarvis knowledge log\n"
        if marker.encode() in old:
            duplicate = True
        else:
            duplicate = False
            mode = target.stat().st_mode & 0o777 if target.exists() else 0o600
            fd, temp_name = tempfile.mkstemp(prefix=".jarvis-write-", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(old.rstrip() + b"\n" + entry.encode("utf-8"))
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(temp_name, mode)
                os.replace(temp_name, target)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
    # The rename is visible to other writers once the lock is released but is durable only after this
    # fsync. The duplicate path syncs too, so a caller never drops its pending copy of an entry
    # whose first writer has not yet made it durable (or failed to).
    dir_fd = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
    return {"written": not duplicate, "duplicate": duplicate, "id": digest, "path": str(target)}


def search(cwd: Path, query: str, budget: int, vault: Path = DEFAULT_VAULT) -> str:
    return bootstrap(cwd, budget=budget, query=query, vault=vault)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("bootstrap", "search"):
        p = sub.add_parser(name)
        p.add_argument("--cwd", type=Path, default=Path.cwd())
        p.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
        if name == "search":
            p.add_argument("query")
    for name in ("claude-hook", "codex-hook"):
        sub.add_parser(name)
    hook = sub.add_parser("auto-hook")
    hook.add_argument("--provider", choices=("codex", "claude"), required=True)
    hook.add_argument("--phase", choices=("stop", "session-end"), required=True)
    w = sub.add_parser("write")
    w.add_argument("--project", required=True)
    w.add_argument("--queue-on-timeout", action="store_true",
                   help="on lock timeout, queue the item for the next flush and exit 3 (not written)")
    args = parser.parse_args()
    if args.command == "bootstrap":
        print(bootstrap(args.cwd, args.budget))
    elif args.command == "search":
        print(search(args.cwd, args.query, args.budget))
    elif args.command in ("claude-hook", "codex-hook"):
        hook_output(args.command.split("-")[0])
    elif args.command == "auto-hook":
        auto_hook(args.provider, args.phase)
    else:
        item = json.load(sys.stdin)
        try:
            result = write_memory(args.project, item["kind"], item["title"], item["body"], item["source"],
                                  status=item.get("status", "confirmed"),
                                  lock_timeout=CLI_LOCK_WAIT_SECONDS)
        except TimeoutError:
            if not args.queue_on_timeout:
                raise
            queue_memory(CLI_SESSION, args.project, {"kind": item["kind"], "title": item["title"],
                         "body": item["body"], "source": item["source"],
                         "status": item.get("status", "confirmed")}, default_state_dir())
            json.dump({"written": False, "queued": True}, sys.stdout)
            sys.stdout.write("\n")
            return 3
        json.dump(result, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, json.JSONDecodeError, KeyError) as exc:
        print(f"jarvis-memory: {exc}", file=sys.stderr)
        raise SystemExit(2)
