import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import zipfile

from ipc_casebook.examples import get_example
from ipc_casebook.server import create_server
from ipc_casebook.storage import MAX_IMPORT_BYTES


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.server = create_server(cls.temporary.name, 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.temporary.cleanup()

    def request(self, method, path, body=None, headers=None, auth=True):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        actual_headers = {}
        if auth:
            actual_headers["X-Casebook-Token"] = self.server.token
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
            actual_headers["Content-Type"] = "application/json"
        actual_headers.update(headers or {})
        connection.request(method, path, body=body, headers=actual_headers)
        response = connection.getresponse()
        data = response.read()
        result = response.status, dict(response.getheaders()), data
        connection.close()
        return result

    def json_request(self, method, path, body=None, **kwargs):
        status, headers, data = self.request(method, path, body, **kwargs)
        return status, json.loads(data)

    def open_example(self, name):
        status, data = self.json_request("POST", "/api/v1/examples/" + name + "/open", {})
        self.assertEqual(201, status, data)
        return data["run_id"]

    def test_01_session_security_and_loopback_health(self):
        status, data = self.json_request("GET", "/api/v1/session", auth=False)
        self.assertEqual(200, status)
        self.assertEqual(self.server.token, data["token"])
        self.assertEqual(401, self.request("GET", "/api/v1/runs", auth=False)[0])
        self.assertEqual(401, self.request("GET", "/api/v1/runs", headers={"X-Casebook-Token": "wrong"})[0])
        self.assertEqual(401, self.request("GET", "/api/v1/runs", headers={"X-Casebook-Token": "é"})[0])
        self.assertEqual(403, self.request("GET", "/api/v1/session", auth=False, headers={"Host": "evil.example"})[0])
        self.assertEqual(403, self.request("GET", "/api/v1/session", auth=False, headers={"Origin": "https://evil.example"})[0])
        self.assertEqual(403, self.request("GET", "/api/v1/session", auth=False, headers={"Sec-Fetch-Site": "cross-site"})[0])
        status, headers, raw = self.request("GET", "/api/v1/health")
        self.assertEqual(200, status)
        self.assertFalse(json.loads(raw)["native"]["target_verified"])
        self.assertEqual("no-store", headers["Cache-Control"])
        self.assertEqual("nosniff", headers["X-Content-Type-Options"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_02_complete_investigation_compare_export_and_replay(self):
        baseline = self.open_example("baseline")
        candidate = self.open_example("candidate")
        status, analysis = self.json_request("GET", "/api/v1/runs/" + baseline)
        self.assertEqual(200, status)
        self.assertEqual("synthetic_fixture", analysis["source_kind"])
        self.assertEqual("fail", analysis["summary"]["state"])
        status, comparison = self.json_request("POST", "/api/v1/comparisons", {"baseline_run_id": baseline, "candidate_run_id": candidate})
        self.assertEqual(201, status)
        self.assertEqual("pass", comparison["state"])
        status, exported = self.json_request("POST", "/api/v1/exports", {"run_id": candidate, "comparison_id": comparison["comparison_id"]})
        self.assertEqual(201, status, exported)
        status, headers, archive = self.request("GET", exported["download_url"])
        self.assertEqual(200, status)
        self.assertEqual("application/zip", headers["Content-Type"])
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            self.assertIn("comparison.json", bundle.namelist())
        status, replayed = self.json_request("POST", "/api/v1/imports", archive, headers={"Content-Type": "application/zip"})
        self.assertEqual(201, status, replayed)
        self.assertTrue(replayed["replayed"])
        self.assertEqual(comparison["comparison_id"], replayed["comparison_id"])

    def test_03_negative_examples_remain_negative(self):
        baseline = self.open_example("baseline")
        incomplete = self.open_example("incomplete")
        bad_candidate = self.open_example("dropped-work")
        mismatch = self.open_example("mismatch")
        _, result = self.json_request("GET", "/api/v1/runs/" + incomplete)
        self.assertEqual("inconclusive", result["summary"]["state"])
        for candidate, expected in [(bad_candidate, "fail"), (mismatch, "inconclusive")]:
            _, result = self.json_request("POST", "/api/v1/comparisons", {"baseline_run_id": baseline, "candidate_run_id": candidate})
            self.assertEqual(expected, result["state"])

    def test_04_pagination_policy_and_raw_capture(self):
        run_id = self.open_example("healthy")
        _, original = self.json_request("GET", "/api/v1/runs/" + run_id + "/raw")
        _, first = self.json_request("GET", "/api/v1/runs/" + run_id + "/events?cursor=0&limit=2")
        self.assertEqual(2, len(first["events"]))
        self.assertEqual(2, first["next_cursor"])
        status, revised = self.json_request("POST", "/api/v1/runs/" + run_id + "/analyses", {"budget_ns": "1"})
        self.assertEqual(200, status)
        self.assertGreater(revised["summary"]["budget_misses"], 0)
        _, raw_after = self.json_request("GET", "/api/v1/runs/" + run_id + "/raw")
        self.assertEqual(original, raw_after)
        self.assertEqual(400, self.request("GET", "/api/v1/runs/" + run_id + "/events?limit=100000")[0])

    def test_05_invalid_requests_fail_with_controlled_errors(self):
        self.assertEqual(400, self.request("POST", "/api/v1/imports", b'{"x":1,"x":2}', headers={"Content-Type": "application/json"})[0])
        self.assertEqual(415, self.request("POST", "/api/v1/imports", b"bad", headers={"Content-Type": "text/plain"})[0])
        self.assertEqual(400, self.request("POST", "/api/v1/imports", b"bad zip", headers={"Content-Type": "application/zip"})[0])
        self.assertEqual(413, self.request("POST", "/api/v1/imports", b"", headers={"Content-Type": "application/json", "Content-Length": str(MAX_IMPORT_BYTES + 1)})[0])
        self.assertEqual(400, self.request("POST", "/api/v1/imports", b"", headers={"Transfer-Encoding": "chunked"})[0])
        self.assertEqual(404, self.request("GET", "/static/../../etc/passwd")[0])
        self.assertEqual(404, self.request("GET", "/api/v1/exports/../../secret/download")[0])
        self.assertEqual(405, self.request("OPTIONS", "/api/v1/runs")[0])

    def test_06_reports_explanations_and_assets(self):
        run_id = self.open_example("baseline")
        status, headers, report = self.request("GET", "/api/v1/runs/" + run_id + "/report")
        self.assertEqual(200, status)
        self.assertIn(b"synthetic", report.lower())
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        status, guide = self.json_request("POST", "/api/v1/runs/" + run_id + "/explain", {})
        self.assertEqual(200, status)
        self.assertEqual("deterministic_rules", guide["mode"])
        self.assertGreater(len(guide["steps"]), 1)
        for path, kind in [("/", "text/html"), ("/static/style.css", "text/css"), ("/static/app.js", "text/javascript")]:
            status, headers, content = self.request("GET", path, auth=False)
            self.assertEqual(200, status, path)
            self.assertTrue(headers["Content-Type"].startswith(kind))
            self.assertGreater(len(content), 100)


if __name__ == "__main__":
    unittest.main()
