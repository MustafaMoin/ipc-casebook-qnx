"""Escaped, offline reports and evidence-bound explanations."""
from html import escape
import json


def _text(value):
    if value is None:
        return "Not available"
    return escape(str(value), quote=True)


def _json(value):
    return escape(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), quote=True)


def evidence_guide(analysis):
    findings = analysis.get("findings", [])
    quality = analysis.get("quality", {})
    summary = analysis.get("summary", {})
    steps = []
    if quality.get("state") != "pass":
        steps.append("Resolve capture-quality issues before interpreting a clean timing result. Complete intervals may still be inspected individually.")
    if summary.get("budget_misses", 0):
        steps.append("Select a budget-breach finding and inspect the original send-enter and send-return records. The interval is application-observed elapsed time.")
    if any(item.get("rule_id") == "R002" for item in findings):
        steps.append("Inspect nested synchronous-call intervals. Their union shows occupied time inside the caller's interval; it does not measure exclusive CPU time or kernel wait states.")
    if analysis.get("functional", {}).get("state") != "pass":
        steps.append("Verify response values and every expected telemetry work-item identity before accepting a faster candidate.")
    steps.extend([
        "Compare captures only when workload, response contract, instrumentation, target profile, clock semantics, and analysis policy are compatible.",
        "Export the original capture, policy and analysis together, then replay the ZIP in a fresh local data directory.",
    ])
    return {"title": "Evidence guide", "mode": "deterministic_rules",
            "summary": "This guide is generated from the recorded findings and validation state. It is not an LLM or an independent root-cause diagnosis.",
            "steps": steps,
            "findings": [{key: item.get(key) for key in ("finding_id", "rule_id", "title", "observation", "hypothesis", "next_check", "event_ids")}
                         for item in findings[:100]],
            "limitations": analysis.get("limitations", []),
            "source_kind": analysis.get("source_kind")}


def render_report(analysis, comparison=None):
    manifest = analysis.get("manifest", {})
    summary = analysis.get("summary", {})
    quality = analysis.get("quality", {})
    functional = analysis.get("functional", {})
    findings = analysis.get("findings", [])
    source = analysis.get("source_kind", manifest.get("source_kind", "unknown"))
    title = manifest.get("label", analysis.get("run_id", "IPC investigation"))
    rows = "".join("<tr><th>" + _text(key.replace("_", " ")) + "</th><td>" + _text(value) + "</td></tr>"
                   for key, value in summary.items())
    finding_html = []
    for item in findings[:300]:
        finding_html.append("<article><p class='eyebrow'>" + _text(item.get("rule_id")) + " · " + _text(item.get("state")) +
                            " · " + _text(item.get("evidence_class")) + "</p><h3>" + _text(item.get("title")) + "</h3>" +
                            "<h4>Observed</h4><p>" + _text(item.get("observation")) + "</p>" +
                            "<h4>Hypothesis</h4><p>" + _text(item.get("hypothesis")) + "</p>" +
                            "<h4>Next check</h4><p>" + _text(item.get("next_check")) + "</p>" +
                            "<details><summary>Evidence references and exact metrics</summary><pre>" +
                            _json({"event_ids": item.get("event_ids", []), "metrics": item.get("metrics", {}),
                                   "limitations": item.get("limitations", [])}) + "</pre></details></article>")
    if not findings:
        finding_html.append("<p>No findings were emitted. Read the capture-quality and functional states before interpreting this result.</p>")
    elif len(findings) > 300:
        finding_html.append("<p>The first 300 findings are shown here. The complete analysis JSON is included in the evidence bundle.</p>")
    comparison_html = ""
    if comparison:
        comparison_html = "<section><h2>Comparison</h2><p>Status: <strong>" + _text(comparison.get("state")) + "</strong></p><pre>" + _json(comparison) + "</pre></section>"
    return ("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>IPC Casebook — """ + _text(title) + """</title>
<style>
:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;background:#f3f3ec;color:#172b24;font:16px/1.55 system-ui,sans-serif}
main{max-width:1050px;margin:40px auto;padding:36px;background:#fcfcf8;border:1px solid #d8ddd3;border-radius:16px}
h1{font-size:36px;line-height:1.12;letter-spacing:-1px}h2{margin-top:32px}h4{margin:18px 0 4px}p{margin:8px 0 14px}
.eyebrow{font:12px ui-monospace,monospace;text-transform:uppercase;letter-spacing:.08em;color:#456254}.notice{border-left:4px solid #94722e;padding:12px 18px;background:#f2e9d6}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px 12px;border-bottom:1px solid #dde1d7;vertical-align:top}th{width:45%;font-weight:500}td{font-family:ui-monospace,monospace}
article{border:1px solid #d8ddd3;border-radius:12px;padding:20px;margin:16px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.6 ui-monospace,monospace;padding:16px;background:#edf0e8;border-radius:8px}
summary{cursor:pointer}footer{margin-top:36px;color:#536459;font-size:13px}.states{display:flex;gap:24px;flex-wrap:wrap}
@media print{body,main{background:white}main{margin:0;padding:0;border:0}article{break-inside:avoid}details{display:block}pre{font-size:10px}}
@media(max-width:600px){main{margin:0;padding:20px;border:0}h1{font-size:28px}}
</style></head><body><main><p class="eyebrow">IPC CASEBOOK / EVIDENCE REPORT</p><h1>""" + _text(title) + "</h1><p class='notice'>Source: <strong>" + _text(source) + "</strong>. " + (
        "This report uses synthetic fixture data. It does not demonstrate execution on QNX." if source == "synthetic_fixture" else
        "The capture declares its source. This report does not independently authenticate the target or certify native execution.") + "</p>" +
        "<div class='states'><p>Timing: <strong>" + _text(summary.get("state")) + "</strong></p><p>Capture quality: <strong>" + _text(quality.get("state")) +
        "</strong></p><p>Functional evidence: <strong>" + _text(functional.get("state")) + "</strong></p></div>" +
        "<section><h2>Measured summary</h2><p>Nanosecond values are exact decimal strings. Missing metrics remain unavailable. p95 requires the engine's minimum sample count.</p><table>" + rows + "</table></section>" +
        "<section><h2>Findings and reasoning</h2>" + "".join(finding_html) + "</section>" + comparison_html +
        "<section><h2>Capture quality</h2><pre>" + _json(quality) + "</pre></section>" +
        "<section><h2>Functional evidence</h2><pre>" + _json(functional) + "</pre></section>" +
        "<section><h2>Provenance and policy</h2><pre>" + _json({"manifest": manifest, "policy": analysis.get("policy"),
          "analysis_id": analysis.get("analysis_id"), "policy_hash": analysis.get("policy_hash"),
          "content_digest": analysis.get("content_digest")}) + "</pre></section>" +
        "<section><h2>Limits of this evidence</h2><pre>" + _json(analysis.get("limitations", [])) + "</pre></section>" +
        "<footer>Generated locally by IPC Casebook. No external fonts, scripts or services. Preserve the original capture and policy with this report. SHA-256 digests are integrity checks, not digital signatures.</footer></main></body></html>")
