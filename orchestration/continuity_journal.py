"""Versioned local continuity journal. Persistence only, never execution authority.

Single trusted local directory, one cooperative POSIX lock, no daemon or DB.
The caller must protect the directory from unrelated writers. Hashes prove
integrity within that trust boundary, not authenticity against its owner.
Corrupt or incomplete bytes are retained; no automatic truncation or reset.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

VERSION = 1
GENESIS_ID = "journal:genesis"
GENESIS_KIND = "journal.created"
FIELDS = {"version", "seq", "prev", "event_id", "kind", "payload", "digest"}


class JournalError(ValueError):
    pass


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _hash(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _body(seq, prev, event_id, kind, payload):
    return {"version": VERSION, "seq": seq, "prev": prev, "event_id": event_id,
            "kind": kind, "payload": payload}


def _event(seq, prev, event_id, kind, payload):
    body = _body(seq, prev, event_id, kind, payload)
    return {**body, "digest": _hash(body)}


def _validate_request(event_id, kind, payload):
    if not _text(event_id) or not _text(kind) or not isinstance(payload, dict):
        raise JournalError("invalid event identity or payload")
    if event_id == GENESIS_ID or kind == GENESIS_KIND:
        raise JournalError("reserved genesis identity")
    # JSON round trip rejects ambiguous key types and unsupported values.
    try:
        encoded = _canonical(payload)
        if json.loads(encoded) != payload:
            raise JournalError("payload must be canonical JSON data")
    except (TypeError, ValueError, OverflowError) as exc:
        raise JournalError("invalid event payload") from exc


def decode(raw):
    """Validate every byte and event; an invalid tail is not an empty journal."""
    if not raw or not raw.endswith(b"\n"):
        raise JournalError("missing genesis or incomplete journal tail")
    result, ids, prev = [], set(), None
    for index, line in enumerate(raw.split(b"\n")[:-1], 1):
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or set(event) != FIELDS:
                raise JournalError("invalid event shape")
            if _canonical(event) != line:
                raise JournalError("noncanonical event bytes")
            if type(event["version"]) is not int or event["version"] != VERSION:
                raise JournalError("unsupported journal version")
            if type(event["seq"]) is not int or event["seq"] != index or event["prev"] != prev:
                raise JournalError("sequence or link mismatch")
            if index == 1:
                if (event["event_id"], event["kind"], event["payload"]) != (GENESIS_ID, GENESIS_KIND, {}):
                    raise JournalError("invalid genesis")
            else:
                _validate_request(event["event_id"], event["kind"], event["payload"])
            if event["event_id"] in ids:
                raise JournalError("duplicate event identity")
            body = {key: value for key, value in event.items() if key != "digest"}
            if event["digest"] != _hash(body):
                raise JournalError("digest mismatch")
            ids.add(event["event_id"])
            prev = event["digest"]
            result.append(event)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise JournalError(f"journal line {index}: {exc}") from exc
    return result


def _open_private(path, flags):
    # The containing directory is a trusted prerequisite. This is not a sandbox.
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid():
            raise JournalError("journal files must be private regular files owned by this user")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise JournalError("journal file permissions are not private")
        return fd
    except BaseException:
        os.close(fd)
        raise


class ContinuityJournal:
    """Independent v2 domain; never reads legacy events as execution authority."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "continuity-v2.jsonl"
        self.lock_path = self.directory / "continuity-v2.lock"
        self.anchor_path = self.directory / "continuity-v2.anchor"

    def _sync_directory(self):
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _anchor_bytes(self, event):
        return _canonical({"version": VERSION, "seq": event["seq"], "digest": event["digest"]}) + b"\n"

    def _verify_anchor(self, events):
        fd = _open_private(self.anchor_path, os.O_RDONLY)
        with os.fdopen(fd, "rb") as file:
            actual = file.read(4097)
        if actual != self._anchor_bytes(events[-1]):
            raise JournalError("journal tip differs from independently published anchor; reconcile")

    def _publish_anchor(self, event, initial=False):
        data = self._anchor_bytes(event)
        if initial:
            fd = _open_private(self.anchor_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            with os.fdopen(fd, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
        else:
            fd, tmp = tempfile.mkstemp(prefix=".continuity-anchor-", dir=self.directory)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(tmp, self.anchor_path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        self._sync_directory()

    def initialize(self):
        """Explicit one-time provisioning. Never adopt or reset an existing file.

        A cut during provisioning can leave partial state. Preserve it and defer;
        a later call is not permission to replace either file.
        """
        lock_fd = _open_private(self.lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            self._sync_directory()
            fd = _open_private(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            genesis = _event(1, None, GENESIS_ID, GENESIS_KIND, {})
            with os.fdopen(fd, "wb") as file:
                file.write(_canonical(genesis) + b"\n")
                file.flush()
                os.fsync(file.fileno())
            self._publish_anchor(genesis, initial=True)
            return genesis
        finally:
            os.close(lock_fd)

    @contextmanager
    def _locked(self, exclusive):
        # No O_CREAT here: losing the journal or lock is a blocking incident.
        fd = _open_private(self.lock_path, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            yield
        finally:
            os.close(fd)

    def read(self):
        with self._locked(False):
            fd = _open_private(self.path, os.O_RDONLY)
            with os.fdopen(fd, "rb") as file:
                events = decode(file.read())
                self._verify_anchor(events)
                return events

    def append(self, *, event_id, kind, payload, expected_tip):
        """Compare-and-append under one lock. Replay acknowledges persisted bytes.

        Replay of an identical event only returns its historic record, not a new
        start, not permission to repeat an effect. Consumers must re-evaluate
        current state and identity under the authority's lock before execution.
        """
        _validate_request(event_id, kind, payload)
        if not _text(expected_tip):
            raise JournalError("expected tip is required")
        with self._locked(True):
            fd = _open_private(self.path, os.O_RDWR)
            with os.fdopen(fd, "r+b") as file:
                events = decode(file.read())
                self._verify_anchor(events)
                old = next((event for event in events if event["event_id"] == event_id), None)
                if old is not None:
                    if old["kind"] != kind or _canonical(old["payload"]) != _canonical(payload):
                        raise JournalError("event identity reused with different content")
                    # A previous write may have reached the filesystem before
                    # its acknowledgement/fsync. Make the replay durable too.
                    os.fsync(file.fileno())
                    return {"status": "recorded", "replayed": True,
                            "event": old, "tip": events[-1]["digest"]}
                tip = events[-1]["digest"]
                if tip != expected_tip:
                    raise JournalError("stale journal tip")
                event = _event(len(events) + 1, tip, event_id, kind, payload)
                file.seek(0, os.SEEK_END)
                file.write(_canonical(event) + b"\n")
                file.flush()
                os.fsync(file.fileno())
                self._publish_anchor(event)
                return {"status": "recorded", "replayed": False,
                        "event": event, "tip": event["digest"]}

    def transact(self, decide):
        """Trusted in-process policy transaction: read, evaluate, append under one lock.

        decide(events) returns (result, event_spec_or_None). It must not perform
        external effects or recurse into this journal. A lost acknowledgement
        does not authorize replay. Generic append remains a trusted-writer API;
        this is not an adversarial same-user isolation boundary.
        """
        with self._locked(True):
            fd = _open_private(self.path, os.O_RDWR)
            with os.fdopen(fd, "r+b") as file:
                events = decode(file.read())
                self._verify_anchor(events)
                result, spec = decide(events)
                if spec is None:
                    return result
                event_id, kind, payload = spec
                _validate_request(event_id, kind, payload)
                if any(e["event_id"] == event_id for e in events):
                    raise JournalError("transaction event identity already exists")
                event = _event(len(events) + 1, events[-1]["digest"], event_id, kind, payload)
                file.seek(0, os.SEEK_END)
                file.write(_canonical(event) + b"\n")
                file.flush()
                os.fsync(file.fileno())
                self._publish_anchor(event)
                return {**result, "event_digest": event["digest"], "sequence": event["seq"]}
