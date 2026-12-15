#!/usr/bin/env python3
"""Create labeled synthetic demo evidence from the actual shipped engine."""
from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ipc_casebook.engine import analyze_capture
from ipc_casebook.examples import list_examples, get_example
from ipc_casebook.reports import render_report
from ipc_casebook.storage import CaseStore


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    output = ROOT / "evidence" / "synthetic"
    output.mkdir(parents=True, exist_ok=True)
    summary = {"source_kind": "synthetic_fixture", "qnx_runtime_measurements": False, "cases": []}
    with tempfile.TemporaryDirectory() as temporary:
        store = CaseStore(temporary)
        for item in list_examples():
            capture = get_example(item["id"])
            save(output / (item["id"] + ".capture.json"), capture)
            result = store.import_capture(capture)
            analysis = store.get_analysis(result["run_id"])
            summary["cases"].append({"example": item["id"], "run_id": result["run_id"], "analysis_id": analysis["analysis_id"],
                "state": analysis["summary"]["state"], "quality": analysis["quality"]["state"],
                "functional": analysis["functional"]["state"], "median_ns": analysis["summary"]["median_ns"],
                "p95_ns": analysis["summary"]["p95_ns"], "content_digest": analysis["content_digest"]})
        comparison = store.compare("synthetic-baseline", "synthetic-candidate")
        save(output / "comparison.json", comparison)
        summary["comparisons"] = [{"candidate": "candidate", "state": comparison["state"]}]
        for candidate in ("mismatch", "dropped-work"):
            negative = store.compare("synthetic-baseline", "synthetic-" + candidate)
            save(output / (candidate + ".comparison.json"), negative)
            summary["comparisons"].append({"candidate": candidate, "state": negative["state"], "comparable": negative["comparable"]})
        exported = store.export("synthetic-candidate", comparison["comparison_id"])
        data = store.get_export(exported["export_id"])
        (ROOT / "evidence" / "SYNTHETIC_CASE.zip").write_bytes(data)
        with tempfile.TemporaryDirectory() as replay_directory:
            replay = CaseStore(replay_directory)
            replayed = replay.import_bundle(data)
            if replay.get_comparison(replayed["comparison_id"]) != comparison:
                raise RuntimeError("Clean synthetic comparison replay differed.")
            summary["clean_replay"] = {"status": "PASS", "comparison_id": replayed["comparison_id"],
                                       "bundle_sha256": exported["sha256"], "bytes": exported["bytes"]}
        report = render_report(store.get_analysis("synthetic-baseline"), comparison)
        (ROOT / "evidence" / "SYNTHETIC_REPORT.html").write_text(report, encoding="utf-8")
    save(ROOT / "evidence" / "SYNTHETIC_RESULTS.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
