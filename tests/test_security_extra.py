"""Independent regression checks for evidence integrity and local API boundaries."""
from __future__ import annotations

from copy import deepcopy
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import quote
import zipfile

from ipc_casebook.engine import CaptureError, analyze_capture, compare_analyses
from ipc_casebook.examples import get_example
from ipc_casebook.server import create_server
from ipc_casebook.storage import CaseStore, StorageError, canonical_bytes, digest, parse_json, read_bundle


def rewrite(data, changes=None, manifest_change=None):
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        files = {item.filename: source.read(item) for item in source.infolist()}
    files.update(changes or {})
    manifest = parse_json(files["bundle.json"])
    if manifest_change:
        manifest_change(manifest)
    manifest["files"] = {name: digest(content) for name, content in files.items() if name != "bundle.json"}
    files["bundle.json"] = canonical_bytes(manifest)
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as target:
        for name, content in files.items():
            target.writestr(name, content)
    return result.getvalue()


def corrupt_deflate(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        member = next(item for item in archive.infolist() if item.compress_type == zipfile.ZIP_DEFLATED)
    offset = member.header_offset
    name_size = int.from_bytes(data[offset + 26:offset + 28], "little")
    extra_size = int.from_bytes(data[offset + 28:offset + 30], "little")
    result = bytearray(data)
    # BFINAL=1, reserved BTYPE=3: valid ZIP structure, invalid DEFLATE stream.
    result[offset + 30 + name_size + extra_size] = 7
    return bytes(result)


def rename_capture(capture, run_id):
    capture = deepcopy(capture)
    capture["manifest"]["run_id"] = run_id
    for event in capture["events"]:
        event["run_id"] = run_id
    return capture


class EvidenceIntegrityExtraTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = CaseStore(Path(self.tmp.name) / "source")
        self.baseline = self.store.import_capture(get_example("baseline"))["run_id"]
        self.candidate = self.store.import_capture(get_example("candidate"))["run_id"]
        self.comparison = self.store.compare(self.baseline, self.candidate)
        exported = self.store.export(self.baseline, self.comparison["comparison_id"])
        self.bundle = self.store.get_export(exported["export_id"])

    def new_store(self, name="target"):
        return CaseStore(Path(self.tmp.name) / name)

    def test_original_bytes_not_only_canonical_content_are_protected(self):
        original = self.store.get_raw_bytes(self.baseline)
        modified = json.dumps(json.loads(original), indent=7).encode("utf-8") + b"\n"
        self.assertNotEqual(original, modified)
        (self.store._run_dir(self.baseline) / "capture.json").write_bytes(modified)
        with self.assertRaises(StorageError):
            self.store.get_raw_bytes(self.baseline)

    def test_bad_comparison_policy_does_not_persist_captures(self):
        malformed = rewrite(self.bundle, manifest_change=lambda m: m["comparison"].update(policy={"unsupported": 1}))
        target = self.new_store()
        with self.assertRaises((CaptureError, StorageError)):
            target.import_bundle(malformed)
        self.assertEqual(target.list_runs(), [])

    def test_failed_bundle_does_not_change_existing_analysis_revision(self):
        target = self.new_store()
        target.import_capture(get_example("baseline"), {"budget_ns": "1000000000"})
        original_analysis = target.get_analysis(self.baseline)
        malformed = rewrite(self.bundle, manifest_change=lambda m: m["comparison"].update(policy={"unsupported": 1}))
        with self.assertRaises((CaptureError, StorageError)):
            target.import_bundle(malformed)
        self.assertEqual(original_analysis, target.get_analysis(self.baseline))
        self.assertEqual(len(target.list_runs()), 1)

    def test_bad_capture_manifest_is_a_controlled_input_error(self):
        for bad_manifest in (None, [], "bad", 3):
            with self.subTest(manifest=bad_manifest):
                malformed = rewrite(self.bundle, {"captures/1/capture.json": canonical_bytes({"manifest": bad_manifest})})
                with self.assertRaises(StorageError):
                    read_bundle(malformed)

    def test_bad_descriptor_types_are_controlled_input_errors(self):
        mutations = [
            lambda m: m["captures"][0].update(path=[]),
            lambda m: m["captures"][0].update(policy_path={}),
            lambda m: m["comparison"].update(baseline_run_id=[]),
            lambda m: m["comparison"].update(candidate_run_id={}),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate), self.assertRaises(StorageError):
                read_bundle(rewrite(self.bundle, manifest_change=mutate))

    def test_corrupt_deflate_is_a_controlled_input_error(self):
        with self.assertRaises(StorageError):
            read_bundle(corrupt_deflate(self.bundle))

    def test_high_compression_ratio_rejected_before_json_processing(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("large.txt", b"0" * (2 * 1024 * 1024))
        with self.assertRaisesRegex(StorageError, "compression ratio"):
            read_bundle(buffer.getvalue())

    def test_both_comparison_revisions_remain_pinned(self):
        original = self.comparison
        self.store.reanalyze(self.baseline, {"budget_ns": "1000000000"})
        self.store.reanalyze(self.candidate, {"budget_ns": "1"})
        export = self.store.export(self.candidate, original["comparison_id"])
        target = self.new_store()
        result = target.import_bundle(self.store.get_export(export["export_id"]))
        self.assertEqual(original, target.get_comparison(result["comparison_id"]))
        self.assertEqual(original["baseline_analysis_id"], target.get_analysis(self.baseline)["analysis_id"])
        self.assertEqual(original["candidate_analysis_id"], target.get_analysis(self.candidate)["analysis_id"])

    def test_saved_analysis_tampering_is_rejected(self):
        analysis = self.store.get_analysis(self.baseline)
        path = self.store._run_dir(self.baseline) / "analyses" / (digest(analysis["analysis_id"].encode()) + ".json")
        analysis["summary"]["state"] = "fabricated_pass"
        path.write_bytes(canonical_bytes(analysis))
        with self.assertRaises(StorageError):
            self.store.get_analysis(self.baseline)

    def test_saved_comparison_tampering_is_rejected(self):
        altered = deepcopy(self.comparison)
        altered["state"] = "fabricated_pass"
        path = self.store.root / "comparisons" / (digest(altered["comparison_id"].encode()) + ".json")
        path.write_bytes(canonical_bytes(altered))
        with self.assertRaises(StorageError):
            self.store.get_comparison(altered["comparison_id"])


class LocalAPIExtraTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = create_server(cls.tmp.name, 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.tmp.cleanup()

    def request(self, method, path, body=None, headers=None, authenticate=True):
        actual = {"X-Casebook-Token": self.server.token} if authenticate else {}
        if isinstance(body, dict):
            body = canonical_bytes(body)
            actual["Content-Type"] = "application/json"
        actual.update(headers or {})
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        self.addCleanup(connection.close)
        connection.request(method, path, body=body, headers=actual)
        response = connection.getresponse()
        return response.status, response.read(), dict(response.getheaders())

    def test_percent_encoded_opaque_run_id_round_trip(self):
        run_id = "opaque/percent%question?fragment# café"
        capture = rename_capture(get_example("healthy"), run_id)
        status, body, _ = self.request("POST", "/api/v1/imports", capture)
        self.assertEqual(status, 201, body)
        path = "/api/v1/runs/" + quote(run_id, safe="")
        status, body, _ = self.request("GET", path)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["run_id"], run_id)
        status, body, _ = self.request("GET", path + "/raw")
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body), capture)

    def test_url_dot_segments_are_rejected_before_persistence(self):
        # Browser URL parsing removes these path components even after
        # encodeURIComponent; accepting them creates UI-unreachable runs.
        for run_id in (".", ".."):
            with self.subTest(run_id=run_id):
                status, body, _ = self.request("POST", "/api/v1/imports", rename_capture(get_example("healthy"), run_id))
                self.assertEqual(status, 400, body)
        self.assertFalse(any(row["run_id"] in {".", ".."} for row in self.server.store.list_runs()))

    def test_active_port_and_origin_are_enforced(self):
        wrong_port = self.port + 1 if self.port < 65535 else self.port - 1
        for headers in ({"Host": f"127.0.0.1:{wrong_port}"},
                        {"Origin": f"http://127.0.0.1:{wrong_port}"},
                        {"Origin": "null"}, {"Sec-Fetch-Site": "same-site"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("GET", "/api/v1/session", headers=headers, authenticate=False)[0], 403)
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_query_token_is_not_an_authentication_bypass(self):
        status, _, _ = self.request("GET", "/api/v1/runs?token=" + self.server.token, authenticate=False)
        self.assertEqual(status, 401)

    def test_duplicate_token_and_host_headers_rejected(self):
        for duplicate in ("Host", "X-Casebook-Token"):
            with self.subTest(header=duplicate):
                connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
                self.addCleanup(connection.close)
                connection.putrequest("GET", "/api/v1/runs", skip_host=True)
                connection.putheader("Host", f"127.0.0.1:{self.port}")
                connection.putheader("X-Casebook-Token", self.server.token)
                connection.putheader(duplicate, f"127.0.0.1:{self.port}" if duplicate == "Host" else self.server.token)
                connection.endheaders()
                response = connection.getresponse()
                response.read()
                self.assertEqual(response.status, 403 if duplicate == "Host" else 401)

    def test_malformed_bundle_uses_400_and_preserves_existing_cases(self):
        store = self.server.store
        run_id = store.import_capture(get_example("healthy"))["run_id"]
        exported = store.export(run_id)
        bundle = store.get_export(exported["export_id"])
        before = store.list_runs()
        malformed = rewrite(bundle, {"captures/1/capture.json": b'{"manifest":[]}'})
        for data in (malformed, corrupt_deflate(bundle)):
            with self.subTest(kind=data[:12]):
                status, _, _ = self.request("POST", "/api/v1/imports", data, {"Content-Type": "application/zip"})
                self.assertEqual(status, 400)
                self.assertEqual(store.list_runs(), before)


class NativeRuntimeEvidenceExtraTests(unittest.TestCase):
    def test_run_end_error_prevents_successful_summary(self):
        capture = get_example("healthy")
        end = next(e for e in capture["events"] if e["event_type"] == "run.end")
        end["status"] = "error"
        end["error_code"] = 5
        analysis = analyze_capture(capture)
        self.assertEqual(analysis["summary"]["state"], "fail")
        self.assertGreater(analysis["summary"]["runtime_errors"], 0)

    def test_collector_error_counters_prevent_successful_summary(self):
        for counter in ("receive_errors", "reply_errors"):
            with self.subTest(counter=counter):
                capture = get_example("healthy")
                summary = next(e for e in capture["events"] if e["event_type"] == "capture.summary")
                summary["attributes"][counter] = 1
                self.assertEqual(analyze_capture(capture)["summary"]["state"], "fail")

    def test_manifest_runtime_failure_prevents_successful_fix(self):
        baseline = analyze_capture(get_example("baseline"))
        candidate = get_example("candidate")
        candidate["manifest"]["capture_status"] = {"run_error": 1, "interrupted": False}
        candidate = analyze_capture(candidate)
        self.assertEqual(candidate["summary"]["state"], "fail")
        self.assertEqual(compare_analyses(baseline, candidate)["state"], "fail")


if __name__ == "__main__":
    unittest.main()
