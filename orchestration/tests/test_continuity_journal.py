import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from continuity_journal import ContinuityJournal, JournalError, decode

ROOT = Path(__file__).resolve().parents[1]


class ContinuityJournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = ContinuityJournal(self.root)
        self.genesis = self.journal.initialize()
        self.tip = self.genesis["digest"]

    def append(self, event_id="e1", payload=None, tip=None):
        return self.journal.append(event_id=event_id, kind="failure.observed",
                                   payload={} if payload is None else payload,
                                   expected_tip=self.tip if tip is None else tip)

    def test_genesis_and_append_persist(self):
        entry = self.append(payload={"attempt": 1})
        self.assertFalse(entry["replayed"])
        self.assertEqual(self.journal.read(), [self.genesis, entry["event"]])
        self.assertEqual(entry["event"]["prev"], self.tip)

    def test_idempotent_ack_does_not_append_or_replace_tip(self):
        first = self.append()
        second = self.append("e2", tip=first["tip"])
        replay = self.append()
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["event"], first["event"])
        self.assertEqual(replay["tip"], second["tip"])
        self.assertEqual(len(self.journal.read()), 3)
        self.assertNotIn("decision", replay)

    def test_conflicting_id_is_rejected(self):
        self.append()
        with self.assertRaisesRegex(JournalError, "different content"):
            self.append(payload={"attempt": 2})
        self.assertEqual(len(self.journal.read()), 2)

    def test_stale_tip_is_rejected(self):
        self.append()
        with self.assertRaisesRegex(JournalError, "stale"):
            self.append("e2")
        self.assertEqual(len(self.journal.read()), 2)

    def test_initialization_never_replaces_existing_history(self):
        self.append()
        before = self.journal.path.read_bytes()
        with self.assertRaises(FileExistsError):
            self.journal.initialize()
        self.assertEqual(self.journal.path.read_bytes(), before)

    def test_missing_journal_or_lock_is_not_empty_state(self):
        self.journal.path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.journal.read()
        with self.assertRaises(FileNotFoundError):
            self.append()
        self.assertFalse(self.journal.path.exists())
        self.journal.lock_path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.journal.read()
        self.assertFalse(self.journal.lock_path.exists())

    def test_incomplete_tail_is_preserved_and_blocks_reads_and_writes(self):
        self.append()
        with self.journal.path.open("ab") as file:
            file.write(b'{"version":1,"partial":')
        before = self.journal.path.read_bytes()
        with self.assertRaisesRegex(JournalError, "incomplete"):
            self.journal.read()
        with self.assertRaisesRegex(JournalError, "incomplete"):
            self.append("e2")
        self.assertEqual(self.journal.path.read_bytes(), before)

    def test_complete_tail_truncation_does_not_erase_history(self):
        genesis = self.journal.path.read_bytes()
        self.append()
        anchor = self.journal.anchor_path.read_bytes()
        self.journal.path.write_bytes(genesis)
        with self.assertRaisesRegex(JournalError, "published anchor"):
            self.journal.read()
        with self.assertRaisesRegex(JournalError, "published anchor"):
            self.append("new")
        self.assertEqual(self.journal.path.read_bytes(), genesis)
        self.assertEqual(self.journal.anchor_path.read_bytes(), anchor)

    def test_cut_after_event_before_anchor_requires_explicit_reconciliation(self):
        original = self.journal._publish_anchor
        old_anchor = self.journal.anchor_path.read_bytes()
        def cut(*args, **kwargs):
            raise OSError("simulated cut after fsync")
        self.journal._publish_anchor = cut
        with self.assertRaises(OSError):
            self.append()
        self.journal._publish_anchor = original
        persisted = self.journal.path.read_bytes()
        self.assertEqual(len(decode(persisted)), 2)
        with self.assertRaisesRegex(JournalError, "published anchor"):
            self.append()
        self.assertEqual(self.journal.path.read_bytes(), persisted)
        self.assertEqual(self.journal.anchor_path.read_bytes(), old_anchor)

    def test_missing_anchor_is_not_recreated(self):
        self.journal.anchor_path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.journal.read()
        with self.assertRaises(FileNotFoundError):
            self.append()
        self.assertFalse(self.journal.anchor_path.exists())

    def test_internal_tamper_is_preserved(self):
        self.append(payload={"attempt": 1})
        before = self.journal.path.read_bytes().replace(b'"attempt":1', b'"attempt":2')
        self.journal.path.write_bytes(before)
        with self.assertRaisesRegex(JournalError, "digest mismatch"):
            self.journal.read()
        with self.assertRaises(JournalError):
            self.append("e2")
        self.assertEqual(self.journal.path.read_bytes(), before)

    def test_noncanonical_bytes_duplicate_keys_and_blank_lines_fail(self):
        raw = self.journal.path.read_bytes()
        for changed in (b" " + raw, raw + b"\n", raw.replace(b'"seq":1', b'"seq":1,"seq":1')):
            with self.subTest(changed=changed):
                with self.assertRaises(JournalError):
                    decode(changed)

    def test_invalid_payload_or_reserved_genesis_rejected(self):
        for payload in ({"x": float("nan")}, {1: "value"}, {"x": (1,)}):
            with self.subTest(payload=payload):
                with self.assertRaises(JournalError):
                    self.append(payload=payload)
        with self.assertRaises(JournalError):
            self.journal.append(event_id="journal:genesis", kind="failure.observed",
                                payload={}, expected_tip=self.tip)
        self.assertEqual(self.journal.read(), [self.genesis])

    def test_symlink_and_public_file_denied(self):
        target = self.root / "foreign.jsonl"
        self.journal.path.rename(target)
        self.journal.path.symlink_to(target)
        with self.assertRaises(OSError):
            self.journal.read()
        self.journal.path.unlink()
        target.rename(self.journal.path)
        self.journal.path.chmod(0o644)
        with self.assertRaises(JournalError):
            self.journal.read()

    def run_concurrent(self, ids):
        worker = """import json, sys
from continuity_journal import ContinuityJournal, JournalError
try:
    result = ContinuityJournal(sys.argv[1]).append(event_id=sys.argv[2],
        kind='failure.observed', payload={}, expected_tip=sys.argv[3])
    print(json.dumps(result))
except JournalError as exc:
    print(json.dumps({'error': str(exc)}))
"""
        processes = [subprocess.Popen([sys.executable, "-c", worker, str(self.root), event_id,
                                       self.tip], cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE) for event_id in ids]
        results = []
        try:
            for process in processes:
                stdout, stderr = process.communicate(timeout=15)
                self.assertEqual(process.returncode, 0, stderr)
                results.append(json.loads(stdout))
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        return results

    def test_concurrent_same_identity_is_one_write(self):
        results = self.run_concurrent(["same"] * 8)
        self.assertEqual(sum(not r["replayed"] for r in results), 1)
        self.assertEqual(sum(r["replayed"] for r in results), 7)
        self.assertEqual(len(self.journal.read()), 2)

    def test_concurrent_distinct_identity_cannot_use_same_tip(self):
        results = self.run_concurrent(["e" + str(i) for i in range(8)])
        self.assertEqual(sum("event" in r for r in results), 1)
        self.assertEqual(sum(r.get("error") == "stale journal tip" for r in results), 7)
        self.assertEqual(len(self.journal.read()), 2)
