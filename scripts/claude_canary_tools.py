#!/usr/bin/env python3
"""Disposable Claude canary tools: prepare, observe and inventory only.

Never launches Claude, changes provider settings, reads credentials or writes
the continuity journal. Use only from a verified checkout, under an explicitly
approved disposable parent. Local filesystem ownership is not an OS sandbox.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shlex
import stat
import sys
import tempfile
import time

# Resolve the checked-out sibling by exact file path. Do not change global
# module search order: unittest discovery has same-named modules elsewhere.
_metadata_path = Path(__file__).resolve().parents[1] / "orchestration" / "hook_metadata.py"
_metadata_spec = importlib.util.spec_from_file_location("_jarvis_canary_hook_metadata", _metadata_path)
if _metadata_spec is None or _metadata_spec.loader is None:
    raise ImportError("hook metadata loader unavailable")
_metadata = importlib.util.module_from_spec(_metadata_spec)
_metadata_spec.loader.exec_module(_metadata)
project_metadata = _metadata.project_metadata

MAX_INPUT = 256 * 1024
MAX_LOG = 256 * 1024
MAX_ENTRIES = 50000
PHASES = ("SessionStart", "Stop", "SessionEnd")
# Fixed labels only; arbitrary first-level names may contain private data.
INVENTORY_CATEGORIES = (".claude", ".claude.json", ".claude/session-env",
                        ".claude/sessions", ".claude/projects",
                        ".claude/plugins", ".claude/settings.json",
                        "other", "unclassified_legacy")


def inventory_category(relative):
    parts = Path(relative).parts
    if len(parts) == 1 and parts[0] in (".claude", ".claude.json"):
        return parts[0]
    if len(parts) >= 2 and parts[0] == ".claude":
        prefix = "/".join(parts[:2])
        if prefix in INVENTORY_CATEGORIES:
            return prefix
    return "other"


def private_dir(path):
    p = Path(path)
    st = p.lstat()
    if (not p.is_absolute() or p.resolve() != p or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid() or st.st_mode & 0o077):
        raise ValueError("private_owned_directory_required")
    return p


def private_file(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                or st.st_nlink != 1 or st.st_mode & 0o077):
            raise ValueError("private_owned_regular_file_required")
        return fd
    except BaseException:
        os.close(fd)
        raise


def secret_for(root):
    with os.fdopen(private_file(root / "capture.key", os.O_RDONLY), "rb") as f:
        key = f.read(33)
    if len(key) != 32:
        raise ValueError("invalid_capture_key")
    return key


def create_file(path, data):
    with os.fdopen(private_file(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def prepare(parent):
    """Explicitly creates NEW fixture-owned paths; never adopts an old run."""
    parent = private_dir(parent)
    root = Path(tempfile.mkdtemp(prefix="claude-canary-", dir=parent))
    (root / "ws").mkdir(mode=0o700)
    (root / "out").mkdir(mode=0o700)
    create_file(root / "capture.key", secrets.token_bytes(32))
    create_file(root / "out" / "events.ndjson", b"")
    create_file(root / "mcp-empty.json", b'{"mcpServers":{}}\n')
    command = shlex.join([sys.executable, "-I", str(Path(__file__).resolve()),
                          "capture", str(root)])
    hooks = {phase: [{"hooks": [{"type": "command", "command": command,
                                "timeout": 2}]}] for phase in PHASES}
    create_file(root / "settings.json", (json.dumps({"hooks": hooks}, indent=2)+"\n").encode())
    return {"status": "PREPARED", "root": str(root), "provider_launched": False,
            "authorizes_execution": False}


def capture(root, raw):
    """Record each received observation, including ambiguous repetitions."""
    root = private_dir(root)
    outdir = private_dir(root / "out")
    if not isinstance(raw, bytes) or len(raw) > MAX_INPUT:
        raise ValueError("payload_too_large")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("invalid_payload")
    projected = project_metadata("claude", data, secret_for(root))
    if projected["status"] == "BLOCKED":
        raise ValueError("metadata_unavailable")
    observed = {**projected, "received_at": datetime.now(timezone.utc).isoformat(),
                "prompt_id_present": "prompt_id" in data,
                "prompt_id_valid": projected["turn_group_digest"] is not None,
                "proof_class": "unattested_hook_observation"}
    line = (json.dumps(observed, sort_keys=True, separators=(",", ":"))+"\n").encode()
    fd = private_file(outdir / "events.ndjson", os.O_WRONLY | os.O_APPEND)
    with os.fdopen(fd, "wb", buffering=0) as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.fstat(f.fileno()).st_size + len(line) > MAX_LOG:
            raise ValueError("capture_log_limit")
        # An incomplete write is a failed observation, not a retry authorization.
        if f.write(line) != len(line):
            raise OSError("incomplete_capture_write")
        os.fsync(f.fileno())
    return observed


def inventory(root, home):
    """Metadata-only inventory of selected state; no traversal of symlinks.

    Entries are HMAC pseudonyms. No filenames or credential file bytes are
    returned; only four specifically named active config/handler files are
    hashed. Not a comprehensive audit of all local or remote side effects.
    """
    root = private_dir(root)
    home = Path(home)
    if not home.is_absolute() or home.resolve() != home or not home.is_dir():
        raise ValueError("invalid_home")
    key = secret_for(root)
    entries = {}
    started = time.monotonic()
    def label(relative):
        return hmac.new(key, relative.encode("utf-8", "surrogateescape"), hashlib.sha256).hexdigest()
    def scan(path):
        if len(entries) >= MAX_ENTRIES or time.monotonic()-started > 20:
            raise ValueError("inventory_bound_exceeded")
        try:
            st = path.lstat()
        except FileNotFoundError:
            return
        relative = str(path.relative_to(home))
        kind = ("symlink" if stat.S_ISLNK(st.st_mode) else "directory"
                if stat.S_ISDIR(st.st_mode) else "file" if stat.S_ISREG(st.st_mode) else "other")
        entries[label(relative)] = {"kind":kind,"mtime_ns":st.st_mtime_ns,"size":st.st_size,
                                    "category":inventory_category(relative)}
        if kind == "directory":
            # Refuse a changed/symlinked directory before descending.
            if path.resolve() != path:
                raise ValueError("inventory_path_changed")
            for child in sorted(path.iterdir()):
                scan(child)
    for name in (".claude", ".claude.json"):
        scan(home / name)
    hashes = {}
    for name in (".claude/settings.json", ".codex/hooks.json", ".codex/config.toml",
                 ".agents/jarvis-memory/jarvis_memory.py"):
        p = home / name
        if not p.exists():
            hashes[name] = None
            continue
        if p.resolve() != p or not p.is_file():
            raise ValueError("active_config_not_regular")
        with p.open("rb") as f:
            raw = f.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:
            raise ValueError("active_config_too_large")
        hashes[name] = hashlib.sha256(raw).hexdigest()
    pending = home / ".agents/jarvis-memory/state/pending"
    if pending.exists() and (pending.resolve()!=pending or not pending.is_dir()):
        raise ValueError("pending_path_unverified")
    return {"status":"OBSERVED","inventory_schema":2,
            "entries":entries,"active_hashes":hashes,
            "pending_count":sum(1 for p in pending.iterdir()) if pending.is_dir() else 0,
            "authorizes_execution":False,"complete_effect_audit":False}


def compare(before, after):
    a,b=before["entries"],after["entries"]
    # Ignore classification metadata for the actual change comparison.
    # Legacy snapshots stay readable; a missing label is never reconstructed.
    def metadata(row):
        return {k:row[k] for k in ("kind","mtime_ns","size")}
    added=sorted(b.keys()-a.keys())
    removed=sorted(a.keys()-b.keys())
    changed=sorted(k for k in a.keys()&b.keys() if metadata(a[k])!=metadata(b[k]))
    counts={}
    for operation, keys, rows in (("added",added,b),("removed",removed,a),("changed",changed,b)):
        for k in keys:
            category=rows[k].get("category","unclassified_legacy")
            if category not in INVENTORY_CATEGORIES:
                category="other"
            if operation=="changed" and "category" in a[k] and a[k]["category"]!=category:
                category="other"
            counts.setdefault(category,{"added":0,"removed":0,"changed":0})[operation]+=1
    return {"added":added,"removed":removed,"changed":changed,
            "changes_by_category":counts,
            "classification_is_authorization":False,
            "active_hashes_equal":before["active_hashes"]==after["active_hashes"],
            "pending_before":before["pending_count"],"pending_after":after["pending_count"],
            "complete_effect_audit":False,"authorizes_execution":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    p=sub.add_parser("prepare");p.add_argument("parent")
    p=sub.add_parser("capture");p.add_argument("root")
    p=sub.add_parser("inventory");p.add_argument("root")
    p.add_argument("label",choices=("before","after"))
    p=sub.add_parser("compare");p.add_argument("root")
    args=parser.parse_args()
    try:
        if args.cmd=="prepare":
            result=prepare(args.parent)
        elif args.cmd=="capture":
            capture(args.root,sys.stdin.buffer.read(MAX_INPUT+1))
            # Never emit context, continuation instruction or raw input.
            return 0
        elif args.cmd=="inventory":
            root=private_dir(args.root)
            result=inventory(root,Path.home().resolve())
            create_file(private_dir(root/"out")/(args.label+".json"),json.dumps(result).encode())
            result={"status":"OBSERVED","entry_count":len(result["entries"]),
                    "active_hashes":result["active_hashes"],"pending_count":result["pending_count"],
                    "complete_effect_audit":False}
        else:
            root=private_dir(args.root)
            def load(name):
                with os.fdopen(private_file(private_dir(root/"out")/name,os.O_RDONLY),"rb") as f:
                    return json.load(f)
            result=compare(load("before.json"),load("after.json"))
        print(json.dumps(result,indent=2))
        return 0
    except (ValueError,TypeError,KeyError,OSError,OverflowError):
        # No raw exception, paths, payload or credentials in hook stderr.
        print("canary observation unavailable",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
