import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def run_cli(self, *arguments):
        # -S disables site-packages: the product must work with the standard library alone.
        return subprocess.run([sys.executable, "-S", "-m", "ipc_casebook", *map(str, arguments)],
                              cwd=ROOT, capture_output=True, text=True, timeout=15)

    def test_complete_cli_workflow_without_site_packages(self):
        data = self.root / "cases"
        for name in ("baseline", "candidate"):
            capture = self.root / (name + ".json")
            result = self.run_cli("examples", name, "--out", capture)
            self.assertEqual(0, result.returncode, result.stderr)
            result = self.run_cli("import", capture, "--data-dir", data)
            self.assertEqual(0, result.returncode, result.stderr)
        compared = self.run_cli("compare", "synthetic-baseline", "synthetic-candidate", "--data-dir", data)
        self.assertEqual(0, compared.returncode, compared.stderr)
        comparison = json.loads(compared.stdout)
        self.assertEqual("pass", comparison["state"])
        bundle = self.root / "case.zip"
        exported = self.run_cli("export", "synthetic-baseline", "--comparison-id", comparison["comparison_id"], "--data-dir", data, "--out", bundle)
        self.assertEqual(0, exported.returncode, exported.stderr)
        replayed = self.run_cli("replay", bundle, "--data-dir", self.root / "fresh")
        self.assertEqual(0, replayed.returncode, replayed.stderr)
        self.assertEqual(comparison["comparison_id"], json.loads(replayed.stdout)["comparison_id"])

    def test_analysis_and_report_are_actual_outputs(self):
        capture, analysis, report = [self.root / name for name in ("capture.json", "analysis.json", "report.html")]
        self.assertEqual(0, self.run_cli("examples", "baseline", "--out", capture).returncode)
        result = self.run_cli("analyze", capture, "--out", analysis, "--report", report)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("fail", json.loads(analysis.read_text())["summary"]["state"])
        self.assertIn("synthetic_fixture", report.read_text())
        self.assertIn("Request latency budget exceeded", report.read_text())

    def test_bad_input_has_controlled_exit_and_no_traceback(self):
        bad = self.root / "bad.json"
        bad.write_text('{"manifest":[]}', encoding="utf-8")
        result = self.run_cli("analyze", bad)
        self.assertEqual(2, result.returncode)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("IPC Casebook:", result.stderr)

    def test_doctor_does_not_infer_native_verification(self):
        result = self.run_cli("doctor")
        self.assertEqual(0, result.returncode)
        self.assertFalse(json.loads(result.stdout)["native_target_verified"])

    def test_help_and_version_do_not_need_setup(self):
        for argument in ("--help", "--version"):
            result = self.run_cli(argument)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("Casebook" if argument == "--version" else "ipc-casebook", result.stdout)

    def test_verdict_gate_distinguishes_pass_fail_and_inconclusive(self):
        for name, expected in (("healthy", 0), ("baseline", 3), ("incomplete", 4)):
            with self.subTest(name=name):
                capture = self.root / (name + ".json")
                analysis = self.root / (name + ".analysis.json")
                self.assertEqual(0, self.run_cli("examples", name, "--out", capture).returncode)
                result = self.run_cli("analyze", capture, "--fail-on-verdict", "--out", analysis)
                self.assertEqual(expected, result.returncode, result.stderr)
                self.assertTrue(analysis.is_file(), "Gate outcomes must retain reviewable evidence.")
                self.assertNotIn("Traceback", result.stderr)

    def test_comparison_gate_writes_evidence_on_regression_and_mismatch(self):
        data = self.root / "cases"
        for name in ("baseline", "candidate", "dropped-work", "mismatch"):
            capture = self.root / (name + ".json")
            self.assertEqual(0, self.run_cli("examples", name, "--out", capture).returncode)
            self.assertEqual(0, self.run_cli("import", capture, "--data-dir", data).returncode)
        for candidate, expected in (("candidate", 0), ("dropped-work", 3), ("mismatch", 4)):
            with self.subTest(candidate=candidate):
                report = self.root / (candidate + ".comparison.json")
                result = self.run_cli("compare", "synthetic-baseline", "synthetic-" + candidate,
                                      "--data-dir", data, "--fail-on-verdict", "--out", report)
                self.assertEqual(expected, result.returncode, result.stderr)
                self.assertTrue(report.is_file())


if __name__ == "__main__":
    unittest.main()
