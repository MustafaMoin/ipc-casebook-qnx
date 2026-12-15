import copy
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from ipc_casebook.examples import get_example
from ipc_casebook.engine import compare_analyses
from ipc_casebook.storage import CaseStore, StorageError, canonical_bytes, digest, parse_json, read_bundle
from ipc_casebook.reports import render_report, evidence_guide


def rewrite_archive(data, changes=None, add=None, update_hashes=False):
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        files = {name: source.read(name) for name in source.namelist()}
    files.update(changes or {})
    files.update(add or {})
    if update_hashes:
        manifest = parse_json(files["bundle.json"])
        manifest["files"] = {name: digest(content) for name, content in files.items() if name != "bundle.json"}
        files["bundle.json"] = canonical_bytes(manifest)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = CaseStore(Path(self.temporary.name) / "first")
        self.capture = get_example("baseline")
        self.run = self.store.import_capture(self.capture)
        self.run_id = self.run["run_id"]

    def test_capture_is_immutable_and_reanalysis_is_versioned(self):
        original = self.store.get_raw_bytes(self.run_id)
        first = self.store.get_analysis(self.run_id)
        revised = self.store.reanalyze(self.run_id, {**first["policy"], "budget_ns": "1000000000"})
        self.assertNotEqual(first["analysis_id"], revised["analysis_id"])
        self.assertEqual(original, self.store.get_raw_bytes(self.run_id))
        self.assertEqual(first, self.store.get_analysis(self.run_id, first["analysis_id"]))
        self.assertEqual(2, self.store.list_runs()[0]["revision_count"])
        changed = copy.deepcopy(self.capture)
        changed["manifest"]["label"] = "Replaced evidence"
        with self.assertRaises(StorageError):
            self.store.import_capture(changed)
        self.assertEqual(original, self.store.get_raw_bytes(self.run_id))

    def test_original_json_bytes_preserved(self):
        other = copy.deepcopy(self.capture)
        other["manifest"]["run_id"] = "byte-preservation"
        for event in other["events"]:
            event["run_id"] = "byte-preservation"
        raw = json.dumps(other, indent=3).encode("utf-8") + b"\n"
        result = self.store.import_capture(other, original_bytes=raw)
        self.assertEqual(raw, self.store.get_raw_bytes(result["run_id"]))

    def test_bundle_round_trip_recomputes_exact_analysis(self):
        exported = self.store.export(self.run_id)
        data = self.store.get_export(exported["export_id"])
        self.assertEqual(exported, self.store.export(self.run_id))
        second = CaseStore(Path(self.temporary.name) / "replay")
        result = second.import_bundle(data)
        self.assertTrue(result["replayed"])
        self.assertEqual(self.store.get_analysis(self.run_id), second.get_analysis(self.run_id))
        self.assertEqual(self.store.get_raw_bytes(self.run_id), second.get_raw_bytes(self.run_id))

    def test_saved_derived_analysis_is_not_trusted_on_replay(self):
        result = self.store.export(self.run_id)
        data = self.store.get_export(result["export_id"])
        modified = rewrite_archive(data, {"captures/1/analysis.json": b'{"state":"fabricated_pass"}'}, update_hashes=True)
        second = CaseStore(Path(self.temporary.name) / "replay")
        second.import_bundle(modified)
        self.assertEqual(self.store.get_analysis(self.run_id), second.get_analysis(self.run_id))

    def test_repetitive_original_bytes_export_and_replay_within_zip_limits(self):
        source = CaseStore(Path(self.temporary.name) / "repetitive-source")
        original = canonical_bytes(self.capture) + b" " * (2 * 1024 * 1024)
        source.import_capture(self.capture, original_bytes=original)
        exported = source.export(self.run_id)
        data = source.get_export(exported["export_id"])
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(archive.getinfo("captures/1/capture.json").compress_type, zipfile.ZIP_STORED)
        replay = CaseStore(Path(self.temporary.name) / "repetitive-replay")
        replay.import_bundle(data)
        self.assertEqual(replay.get_raw_bytes(self.run_id), original)

    def test_deep_store_can_import_compare_export_and_replay(self):
        directory = Path(self.temporary.name).resolve() / ("release-" + "a" * 140)
        if os.name == "nt":
            self.addCleanup(shutil.rmtree, "\\\\?\\" + str(directory), True)
        store = CaseStore(directory / "cases")
        store.import_capture(self.capture)
        candidate_id = store.import_capture(get_example("candidate"))["run_id"]
        compared = store.compare(self.run_id, candidate_id)
        exported = store.export(self.run_id, compared["comparison_id"])
        restored = CaseStore(directory / "restored")
        restored.import_bundle(store.get_export(exported["export_id"]))
        self.assertEqual(compared, restored.get_comparison(compared["comparison_id"]))
        self.assertEqual(len(restored.list_runs()), 2)

    def test_integrity_and_path_attack_rejected(self):
        result = self.store.export(self.run_id)
        data = self.store.get_export(result["export_id"])
        with self.assertRaises(StorageError):
            read_bundle(rewrite_archive(data, {"captures/1/capture.json": b"{}"}))
        for path in ("../outside", "/absolute", "C:/drive", "a\\b", "a/./b"):
            with self.subTest(path=path), self.assertRaises(StorageError):
                read_bundle(rewrite_archive(data, add={path: b"malicious"}, update_hashes=True))

    def test_bad_comparison_bundle_does_not_write_runs(self):
        result = self.store.export(self.run_id)
        data = self.store.get_export(result["export_id"])
        manifest, _ = read_bundle(data)
        manifest["comparison"] = {"baseline_run_id": self.run_id, "candidate_run_id": "missing"}
        data = rewrite_archive(data, {"bundle.json": canonical_bytes(manifest)})
        second = CaseStore(Path(self.temporary.name) / "replay")
        with self.assertRaises(StorageError):
            second.import_bundle(data)
        self.assertEqual([], second.list_runs())

    def test_comparison_bundle_pins_analysis_revisions(self):
        candidate = self.store.import_capture(get_example("candidate"))["run_id"]
        comparison = self.store.compare(self.run_id, candidate, {"relative_tolerance": 0.05})
        self.store.reanalyze(self.run_id, {"budget_ns": "1000000000"})
        exported = self.store.export(self.run_id, comparison["comparison_id"])
        second = CaseStore(Path(self.temporary.name) / "replay")
        replayed = second.import_bundle(self.store.get_export(exported["export_id"]))
        self.assertEqual(comparison, second.get_comparison(replayed["comparison_id"]))
        self.assertEqual(comparison["baseline_analysis_id"], second.get_analysis(self.run_id)["analysis_id"])

    def test_reopen_preserves_saved_evidence(self):
        reopened = CaseStore(self.store.root)
        self.assertEqual(self.store.list_runs(), reopened.list_runs())
        self.assertEqual(self.capture, reopened.get_raw(self.run_id))

    def test_oversize_derived_comparison_is_rejected_before_saving(self):
        isolated = CaseStore(Path(self.temporary.name) / "large-metadata")
        ids = []
        for name in ("baseline", "candidate"):
            capture = get_example(name)
            capture["manifest"]["build_settings"] = {"recorded_setting": "x" * 100000}
            ids.append(isolated.import_capture(capture)["run_id"])
        analyses = [isolated.get_analysis(run_id) for run_id in ids]
        result_size = len(canonical_bytes(compare_analyses(*analyses)))
        self.assertTrue(all(len(canonical_bytes(item)) < result_size for item in analyses))
        with patch("ipc_casebook.storage.MAX_EXPANDED_BYTES", result_size - 1):
            with self.assertRaisesRegex(StorageError, "Derived comparison exceeds"):
                isolated.compare(*ids)
        self.assertEqual([], list((isolated.root / "comparisons").glob("*.json")))
        result = isolated.compare(*ids)
        self.assertEqual(result, isolated.get_comparison(result["comparison_id"]))

    def test_raw_tampering_is_detected(self):
        path = self.store._run_dir(self.run_id) / "capture.json"
        modified = copy.deepcopy(self.capture)
        modified["manifest"]["label"] = "Modified on disk"
        path.write_bytes(canonical_bytes(modified))
        with self.assertRaises(StorageError):
            self.store.get_raw(self.run_id)

    def test_untrusted_report_content_is_escaped(self):
        analysis = self.store.get_analysis(self.run_id)
        payload = '<img src=x onerror="alert(1)"><script>bad()</script>'
        analysis["manifest"]["label"] = payload
        analysis["findings"][0]["observation"] = payload
        rendered = render_report(analysis)
        self.assertNotIn(payload, rendered)
        self.assertIn("&lt;img", rendered)
        self.assertNotIn("<script>", rendered)
        self.assertIn("synthetic", rendered.lower())
        self.assertEqual("deterministic_rules", evidence_guide(analysis)["mode"])


class ParserBoundaryTests(unittest.TestCase):
    def test_duplicate_nonfinite_and_invalid_encoding_rejected(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":Infinity}', b"\xff", b"{broken"):
            with self.subTest(raw=raw), self.assertRaises(StorageError):
                parse_json(raw)

    def test_duplicate_zip_members_and_symlinks_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            info = zipfile.ZipInfo("symlink")
            info.external_attr = 0o120777 << 16
            archive.writestr(info, b"/etc/passwd")
        with self.assertRaises(StorageError):
            read_bundle(buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
