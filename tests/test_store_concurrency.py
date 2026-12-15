"""Exercise real concurrent processes, not mocked lock calls."""
import multiprocessing
import os
from pathlib import Path
import tempfile
import threading
import unittest

from ipc_casebook.examples import get_example
from ipc_casebook.storage import CaseStore, StorageError, canonical_bytes, parse_json


def _revision_worker(root, number, start, output):
    try:
        store = CaseStore(root)
        if not start.wait(10):
            raise RuntimeError("Worker start was not signaled.")
        revisions = []
        for revision in range(4):
            budget = str(100000000 + number * 1000 + revision)
            result = store.reanalyze("synthetic-baseline", {"budget_ns": budget})
            if result["policy"]["budget_ns"] != budget:
                raise AssertionError("Reanalysis returned another writer's revision.")
            revisions.append(result["analysis_id"])
        output.put(("ok", revisions))
    except BaseException as exc:
        output.put(("error", repr(exc)))


def _try_held_lock(root, output):
    store = CaseStore(root)
    store.lock.timeout = 0.15
    try:
        with store.lock:
            output.put("unexpected acquisition")
    except StorageError as exc:
        output.put(str(exc))


def _exit_while_locked(root, connection):
    store = CaseStore(root)
    with store.lock:
        connection.send("locked")
        os._exit(0)


class StoreConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "cases"
        self.store = CaseStore(self.root)
        self.store.import_capture(get_example("baseline"))
        self.context = multiprocessing.get_context("spawn")

    def _cleanup_process(self, process):
        if process.is_alive():
            process.terminate()
        process.join(5)

    def test_multiple_processes_keep_every_revision_and_own_result(self):
        start, output = self.context.Event(), self.context.Queue()
        workers = [self.context.Process(target=_revision_worker, args=(str(self.root), n, start, output))
                   for n in range(3)]
        for process in workers:
            process.start()
            self.addCleanup(self._cleanup_process, process)
        start.set()
        results = [output.get(timeout=15) for _ in workers]
        for process in workers:
            process.join(5)
            self.assertEqual(0, process.exitcode)
        self.assertTrue(all(status == "ok" for status, _ in results), results)
        all_ids = {item for _, items in results for item in items}
        self.assertEqual(12, len(all_ids))
        self.assertEqual(13, self.store.list_runs()[0]["revision_count"])
        for analysis_id in all_ids:
            self.assertEqual(analysis_id, self.store.get_analysis("synthetic-baseline", analysis_id)["analysis_id"])
        self.assertEqual([], list(self.root.rglob("*.tmp")))
        output.close()

    def test_second_process_times_out_while_lock_is_held(self):
        output = self.context.Queue()
        process = self.context.Process(target=_try_held_lock, args=(str(self.root), output))
        with self.store.lock:
            process.start()
            self.addCleanup(self._cleanup_process, process)
            self.assertIn("storage is busy", output.get(timeout=10))
        process.join(5)
        self.assertEqual(0, process.exitcode)
        with self.store.lock:
            self.assertEqual(1, len(self.store.list_runs()))
        output.close()

    def test_os_releases_lock_after_process_exits_without_cleanup(self):
        receiving, sending = self.context.Pipe(duplex=False)
        process = self.context.Process(target=_exit_while_locked, args=(str(self.root), sending))
        process.start()
        self.addCleanup(self._cleanup_process, process)
        self.assertTrue(receiving.poll(10), "Child did not acquire the lock.")
        self.assertEqual("locked", receiving.recv())
        process.join(5)
        self.assertEqual(0, process.exitcode)
        with self.store.lock:
            self.assertEqual(1, len(self.store.list_runs()))
        receiving.close()
        sending.close()

    def test_separate_store_instances_share_reentrant_lock(self):
        reopened = CaseStore(self.root / ".")
        self.assertIs(self.store.lock, reopened.lock)
        with self.store.lock, reopened.lock:
            self.assertEqual(1, len(reopened.list_runs()))

    def test_exception_releases_lock_for_another_thread(self):
        with self.assertRaises(RuntimeError):
            with self.store.lock:
                raise RuntimeError("Injected failure")
        finished = threading.Event()
        errors = []
        def read_cases():
            try:
                CaseStore(self.root).list_runs()
                finished.set()
            except BaseException as exc:
                errors.append(repr(exc))
        worker = threading.Thread(target=read_cases, daemon=True)
        worker.start()
        worker.join(3)
        self.assertTrue(finished.is_set(), errors)


class JsonHardeningTests(unittest.TestCase):
    def test_container_depth_boundary_including_empty_container(self):
        self.assertIsInstance(parse_json(b"[" * 128 + b"]" * 128), list)
        with self.assertRaises(StorageError):
            parse_json(b"[" * 129 + b"]" * 129)

    def test_deep_valid_payload_survives_storage_export_and_replay(self):
        capture = get_example("healthy")
        nested = 7
        for _ in range(125):
            nested = [nested]
        capture["responses"][0]["expected"] = nested
        capture["responses"][0]["actual"] = nested
        with tempfile.TemporaryDirectory() as temporary:
            store = CaseStore(Path(temporary) / "original")
            result = store.import_capture(capture)
            analysis = store.get_analysis(result["run_id"])
            self.assertEqual(1, len(store.list_runs()))
            exported = store.export(result["run_id"])
            replay = CaseStore(Path(temporary) / "replay")
            replay.import_bundle(store.get_export(exported["export_id"]))
            self.assertEqual(analysis, replay.get_analysis(result["run_id"]))

    def test_surrogates_and_numeric_overflow_are_controlled_errors(self):
        for raw in (b'{"a":"\\ud800"}', b'{"\\udfff":1}', b'{"a":1e999}',
                    ('{"a":' + '9' * 5000 + '}').encode("ascii")):
            with self.subTest(raw=raw[:40]), self.assertRaises(StorageError):
                parse_json(raw)

    def test_valid_unicode_round_trip(self):
        value = {"title": "QNX — ثبوت 🧪"}
        self.assertEqual(value, parse_json(canonical_bytes(value)))
        self.assertEqual("🧪", parse_json(b'"\\ud83e\\uddea"'))

    def test_invalid_canonical_value_and_identifier_are_controlled(self):
        with self.assertRaises(StorageError):
            canonical_bytes({"a": "\ud800"})
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(StorageError):
                CaseStore(temporary).get_analysis("\udfff")

    def test_deep_json_is_rejected_before_recursive_processing(self):
        raw = b"[" * 130 + b"0" + b"]" * 130
        with self.assertRaises(StorageError):
            parse_json(raw)
        capture = get_example("baseline")
        nested = {}
        capture["metadata"] = nested
        for _ in range(600):
            child = {}
            nested["child"] = child
            nested = child
        with tempfile.TemporaryDirectory() as temporary:
            store = CaseStore(temporary)
            with self.assertRaises(StorageError):
                store.import_capture(capture)
            self.assertEqual([], store.list_runs())


if __name__ == "__main__":
    unittest.main()
