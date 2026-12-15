#!/usr/bin/env python3
"""Optional browser acceptance check against the real IPC Casebook server.

This script is a development check, not a runtime dependency or QNX test.
See docs/UI_REVIEW.md for the recorded authoring-environment status. Including
this script or compiling its Python source is not evidence that it was run.

Install Playwright and its Chromium browser in a suitable local development
environment, then run this script from the repository. It starts a fresh,
temporary loopback server and keeps screenshots/downloads in --artifacts.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import traceback
import zipfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headed", action="store_true", help="Show the browser while exercising the UI")
    parser.add_argument("--browser-executable", help="Use an explicitly installed Chromium executable")
    parser.add_argument("--artifacts", default=str(PROJECT_ROOT / "browser_artifacts"), help="Screenshots, downloaded ZIP, and check report")
    args = parser.parse_args(argv)
    artifacts = Path(args.artifacts).expanduser().resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    report = {"status": "NOT_RUN", "native_qnx_execution": "NOT_RUN", "checks": [], "limitations": [
        "Uses synthetic fixtures and a real local host server, not a QNX runtime.",
        "Automated layout checks supplement, not replace, manual visual and screen-reader review.",
        "CSS zoom emulation is labeled separately from browser-native zoom.",
    ]}
    try:
        from playwright.sync_api import sync_playwright, expect
    except ImportError:
        report["reason"] = "Optional Playwright dependency is unavailable; no browser checks ran."
        (artifacts / "browser-smoke-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(report["reason"] + " See docs/UI_REVIEW.md for development-environment setup.", file=sys.stderr)
        print("Report:", artifacts / "browser-smoke-report.json")
        return 2
    from ipc_casebook.examples import get_example
    from ipc_casebook.server import create_server

    errors = []
    browser = None
    browser_started = False
    page = None

    def passed(name):
        report["checks"].append({"name": name, "status": "PASS"})
        print("PASS:", name)

    with tempfile.TemporaryDirectory(prefix="casebook-browser-") as temporary:
        temporary_path = Path(temporary)
        server = create_server(temporary_path / "cases", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = "http://127.0.0.1:" + str(server.server_address[1])
        try:
            with sync_playwright() as playwright:
                launch = {"headless": not args.headed}
                if args.browser_executable:
                    launch["executable_path"] = args.browser_executable
                browser = playwright.chromium.launch(**launch)
                browser_started = True
                report["status"] = "RUNNING"
                report["browser"] = {"name": "Chromium", "version": browser.version}
                context = browser.new_context(viewport={"width": 1440, "height": 1050}, accept_downloads=True)
                page = context.new_page()
                page.set_default_timeout(15000)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url, wait_until="domcontentloaded")
                expect(page.locator("#emptyState")).to_be_visible()
                expect(page.locator("#connectionStatus")).to_have_class(re.compile(r"\bonline\b"))
                passed("Fresh local store shows an honest empty state")

                def open_example(title):
                    page.locator("#examplesButton").click()
                    expect(page.locator("#detailsDialog")).to_be_visible()
                    card = page.locator(".example-card").filter(has=page.get_by_role("heading", name=title, exact=True))
                    card.get_by_role("button", name="Open example →", exact=True).click()
                    expect(page.locator("#detailsDialog")).not_to_be_visible()
                    expect(page.locator("#workspace")).to_be_visible()
                    expect(page.locator("#sourceBadge")).to_have_text("SYNTHETIC FIXTURE")
                    return page.locator("#runSelect").input_value()

                baseline_id = open_example("Slow synchronous telemetry")
                expect(page.locator("#timelineHost svg")).to_be_visible()
                expect(page.get_by_role("region", name="Scrollable application span timeline")).to_be_visible()
                expect(page.locator("#analysisStats .stat").filter(has_text="Budget misses").locator("strong")).to_have_text("3")
                page.screenshot(path=str(artifacts / "investigate-desktop.png"), full_page=True)
                passed("Baseline fixture is analyzed, labeled synthetic, and drawn from API data")

                page.locator("#findingList .finding-row").first.click()
                page.locator("#viewFindingEvidence").click()
                expect(page.locator("#evidenceRailTitle")).to_be_focused()
                page.locator("#evidenceContent .evidence-event-button").first.click()
                expect(page.get_by_role("heading", name="Original captured record", exact=True)).to_be_visible()
                expect(page.get_by_role("region", name="Original captured record JSON")).to_be_visible()
                expect(page.locator("#dialogBody")).to_contain_text("casebook.capture.v1")
                expect(page.locator("#dialogBody")).to_contain_text("/events/")
                page.locator("#dialogCloseButton").click()
                passed("Finding opens preserved original JSON with an exact source reference")

                page.locator("#tabInvestigate").focus()
                page.keyboard.press("ArrowRight")
                expect(page.locator("#tabCompare")).to_have_attribute("aria-selected", "true")
                page.keyboard.press("End")
                expect(page.locator("#tabEvidence")).to_have_attribute("aria-selected", "true")
                page.keyboard.press("Home")
                expect(page.locator("#tabInvestigate")).to_have_attribute("aria-selected", "true")
                page.locator(".table-alternative summary").click()
                page.locator("#spanTableBody .row-select").last.focus()
                page.keyboard.press("Enter")
                expect(page.locator("#spanTableBody .row-select").last).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#spanTableBody .row-select").last).to_be_focused()
                page.locator(".table-alternative .table-scroll").focus()
                expect(page.locator(".table-alternative .table-scroll")).to_be_focused()
                passed("Tabs and the tabular span alternative work with the keyboard")

                page.locator("#budgetInput").fill("50")
                page.locator("#budgetApplyButton").click()
                expect(page.locator("#analysisStats .stat").filter(has_text="Budget misses").locator("strong")).to_have_text("0")
                expect(page.locator("#budgetApplyButton")).to_be_enabled()
                page.locator("#budgetInput").fill("10")
                page.locator("#budgetApplyButton").click()
                expect(page.locator("#analysisStats .stat").filter(has_text="Budget misses").locator("strong")).to_have_text("3")
                expect(page.locator("#budgetApplyButton")).to_be_enabled()
                passed("Budget edit creates a recomputed analysis and can be restored")

                page.locator("#explainButton").click()
                expect(page.locator("#detailsDialog")).to_be_visible()
                expect(page.locator("#dialogBody")).to_contain_text("RULE-BASED · NO EXTERNAL LLM")
                page.locator("#dialogCloseButton").click()
                passed("Explanation is a real deterministic guide and labeled accordingly")

                candidate_id = open_example("Deferred telemetry candidate")
                expect(page.locator('#timelineHost [data-relation="background"]')).to_have_count(1)
                expect(page.locator("#spanTableBody")).to_contain_text("Linked background")
                expect(page.locator("#timelineSemantics")).to_contain_text("not synchronous child waits")
                passed("Candidate timeline shows explicitly linked background work without implying a synchronous wait")
                page.locator("#tabEvidence").click()
                with page.expect_download(timeout=30000) as raw_download_info:
                    page.locator("#rawDownloadButton").click()
                raw_download = artifacts / "candidate-original.json"
                raw_download_info.value.save_as(raw_download)
                assert raw_download.read_bytes() == server.store.get_raw_bytes(candidate_id)
                passed("Original capture download preserves stored source bytes exactly")
                page.locator("#tabCompare").click()
                page.locator("#baselineSelect").select_option(baseline_id)
                page.locator("#candidateSelect").select_option(candidate_id)
                page.locator(".comparison-policy summary").click()
                page.locator("#absoluteToleranceInput").fill("invalid")
                page.locator(".comparison-policy summary").click()
                page.locator("#compareButton").click()
                expect(page.locator("#absoluteToleranceInput")).to_have_attribute("aria-invalid", "true")
                expect(page.locator("#absoluteToleranceInput")).to_be_focused()
                expect(page.locator("#compareButton")).to_be_enabled()
                page.locator("#absoluteToleranceInput").fill("0")
                passed("Invalid comparison tolerance opens its disclosure and focuses the field")
                page.locator("#compareButton").click()
                expect(page.locator("#comparisonStatus")).to_contain_text("checks passed")
                expect(page.locator("#globalNotice")).to_be_hidden()
                expect(page.locator("#comparisonStatus")).to_contain_text("synthetic evidence")
                expect(page.locator("#comparisonMetricBody")).to_contain_text("Latency samples")
                expect(page.locator("#compareButton")).to_be_enabled()
                page.screenshot(path=str(artifacts / "compare-desktop.png"), full_page=True)
                passed("Comparable synthetic candidate passes the actual verification policy")
                page.locator("#relativeToleranceInput").fill("1")
                expect(page.locator("#comparisonResult")).to_be_hidden()
                expect(page.locator("#includeComparison")).to_be_disabled()
                page.locator("#compareButton").click()
                expect(page.locator("#comparisonStatus")).to_contain_text("checks passed")
                expect(page.locator("#compareButton")).to_be_enabled()
                passed("Editing comparison policy clears the earlier verdict until recomputed")

                bad_id = open_example("Fast but incorrect change")
                page.locator("#tabCompare").click()
                page.locator("#baselineSelect").select_option(baseline_id)
                page.locator("#candidateSelect").select_option(bad_id)
                page.locator("#compareButton").click()
                expect(page.locator("#comparisonStatus")).to_contain_text("failed check")
                expect(page.locator("#comparisonFunctional")).to_contain_text("Fail")
                expect(page.locator("#compareButton")).to_be_enabled()
                passed("Fast candidate with dropped work does not receive a pass")

                page.locator("#tabEvidence").click()
                page.locator("#includeComparison").check()
                with page.expect_download(timeout=30000) as download_info:
                    page.locator("#exportButton").click()
                exported = artifacts / "case-export.zip"
                download_info.value.save_as(exported)
                with zipfile.ZipFile(exported) as archive:
                    assert archive.testzip() is None
                    assert "bundle.json" in archive.namelist()
                    assert "comparison.json" in archive.namelist()
                expect(page.locator("#exportReceipt")).to_contain_text("SHA-256")
                passed("Real evidence ZIP downloads with comparison and bundle manifest")

                page.locator("#captureInput").set_input_files(str(exported))
                expect(page.locator("#globalNotice")).to_contain_text("Imported")
                expect(page.locator("#sourceBadge")).to_have_text("SYNTHETIC FIXTURE")
                expect(page.locator("#importButton")).to_be_enabled()
                passed("Exported ZIP reimports through the actual upload route")

                capture = get_example("healthy")
                literal = 'Literal <img src=x onerror="window.casebookUnexpectedMarkup=true"> text ' + 'unbroken' * 40
                capture["manifest"]["label"] = literal
                capture_path = temporary_path / "literal-text.json"
                capture_path.write_text(json.dumps(capture), encoding="utf-8")
                page.locator("#captureInput").set_input_files(str(capture_path))
                expect(page.locator("#pageDescription")).to_have_text(literal)
                assert page.locator("#pageDescription img").count() == 0
                assert page.evaluate("window.casebookUnexpectedMarkup === undefined")
                expect(page.locator("#importButton")).to_be_enabled()
                passed("JSON import renders source labels literally, without injected markup")

                malformed = temporary_path / "broken.json"
                malformed.write_text('{"manifest":', encoding="utf-8")
                previous_id = page.locator("#runSelect").input_value()
                page.locator("#captureInput").set_input_files(str(malformed))
                expect(page.locator("#globalNotice")).to_have_class(re.compile(r"\berror\b"))
                assert page.locator("#runSelect").input_value() == previous_id
                expect(page.locator("#workspace")).to_be_visible()
                passed("Malformed import reports an error and preserves the current investigation")

                def unavailable_run(route):
                    route.fulfill(status=404, content_type="application/json", body=json.dumps({"error": "Simulated capture unavailable"}))

                unavailable_url = url + "/api/v1/runs/" + baseline_id
                page.route(unavailable_url, unavailable_run)
                try:
                    page.locator("#runSelect").select_option(baseline_id)
                    expect(page.locator("#globalNotice")).to_contain_text("Simulated capture unavailable")
                    expect(page.locator("#runSelect")).to_have_value(previous_id)
                    expect(page.locator("#pageDescription")).to_have_text(literal)
                    passed("Simulated run-load failure restores the selector and keeps the displayed evidence")
                finally:
                    page.unroute(unavailable_url, unavailable_run)

                page.locator("#dismissNotice").click()
                page.locator("#tabInvestigate").click()
                for width, height, label in [(1440, 1050, "desktop"), (900, 1100, "tablet"), (390, 844, "phone")]:
                    page.set_viewport_size({"width": width, "height": height})
                    page.screenshot(path=str(artifacts / ("layout-" + label + ".png")), full_page=True)
                    overflow = page.evaluate("Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) > window.innerWidth + 2")
                    assert not overflow, "Whole-page horizontal overflow at " + str(width) + "px; internal trace/table scrolling is allowed."
                    expect(page.locator("#importButton")).to_be_visible()
                    expect(page.locator("#qualityButton")).to_be_visible()
                    if label == "phone":
                        assert page.locator("#pageDescription").evaluate("(el) => el.scrollHeight > el.clientHeight")
                        assert page.locator("#pageDescription").get_attribute("title") == literal
                    passed("No whole-page overflow at " + str(width) + "px")

                page.set_viewport_size({"width": 1440, "height": 1050})
                if page.evaluate("CSS.supports('zoom', '2')"):
                    page.evaluate("document.documentElement.style.zoom = '2'")
                    page.screenshot(path=str(artifacts / "layout-css-zoom-200.png"), full_page=True)
                    assert not page.evaluate("document.body.getBoundingClientRect().right > window.innerWidth + 2")
                    expect(page.locator("#importButton")).to_be_visible()
                    page.evaluate("document.documentElement.style.zoom = ''")
                    passed("200% CSS zoom emulation preserves primary controls (manual browser zoom still required)")
                else:
                    report["checks"].append({"name": "200% CSS zoom emulation", "status": "NOT_SUPPORTED"})
                assert not errors, "Browser JavaScript errors: " + "; ".join(errors)
                passed("No browser JavaScript exceptions during the workflow")
                report["status"] = "PASS"
                browser.close()
                browser = None
        except Exception as error:
            report["status"] = "FAIL" if browser_started else "NOT_RUN"
            report["error"] = str(error)
            report["traceback"] = traceback.format_exc()
            if page is not None:
                try:
                    page.screenshot(path=str(artifacts / "failure.png"), full_page=True)
                except Exception:
                    pass
            print(report["status"] + ":", error, file=sys.stderr)
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            report["browser_errors"] = errors
            (artifacts / "browser-smoke-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Report:", artifacts / "browser-smoke-report.json")
    return 0 if report["status"] == "PASS" else 2 if report["status"] == "NOT_RUN" else 1


if __name__ == "__main__":
    raise SystemExit(main())
