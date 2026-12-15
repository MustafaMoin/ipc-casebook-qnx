#!/usr/bin/env python3
"""Static UI source checks only; this does not render or operate a browser."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.references, self.inline_handlers = [], [], []

    def handle_starttag(self, tag, attributes):
        fields = dict(attributes)
        if "id" in fields:
            self.ids.append(fields["id"])
        for name in ("for", "aria-controls", "aria-labelledby", "aria-describedby", "aria-errormessage"):
            if fields.get(name):
                self.references.extend(fields[name].split())
        self.inline_handlers.extend(name for name in fields if name.startswith("on"))


def main():
    html = (ROOT / "ipc_casebook/static/index.html").read_text(encoding="utf-8")
    javascript = (ROOT / "ipc_casebook/static/app.js").read_text(encoding="utf-8")
    doc = Document()
    doc.feed(html)
    checks = {
        "unique_html_ids": len(doc.ids) == len(set(doc.ids)),
        "aria_and_label_targets_exist": not (set(doc.references) - set(doc.ids)),
        "no_inline_event_handlers": not doc.inline_handlers,
        "no_unsafe_html_assignment_or_eval": not re.search(r"\.innerHTML\s*=|\.outerHTML\s*=|\beval\s*\(", javascript),
        "no_remote_script_or_stylesheet_urls": not re.search(r'''<(?:script|link)[^>]+(?:src|href)=["']https?://''', html),
    }
    referenced_ids = set(re.findall(r"\$\(['\"]([^'\"]+)['\"]\)", javascript))
    checks["literal_js_element_ids_exist"] = not (referenced_ids - set(doc.ids))
    executable = shutil.which("node")
    syntax = {"status": "NOT_RUN", "reason": "Node is unavailable; it is not a runtime dependency."}
    if executable:
        result = subprocess.run([executable, "--check", str(ROOT / "ipc_casebook/static/app.js")], capture_output=True, text=True, timeout=20)
        syntax = {"status": "PASS" if result.returncode == 0 else "FAIL", "diagnostic": result.stdout + result.stderr}
    report = {"schema_version": "casebook.ui-static.v1", "html_ids": len(doc.ids),
              "checks": {key: "PASS" if value else "FAIL" for key, value in checks.items()},
              "javascript_syntax": syntax,
              "automated_css_parse": {"status": "NOT_RUN", "reason": "No CSS parser is available in the recorded development environment; CSS source was manually reviewed."},
              "rendered_browser": "NOT_RUN", "keyboard_and_screen_reader": "NOT_RUN",
              "status": "PASS" if all(checks.values()) and syntax["status"] != "FAIL" else "FAIL"}
    output = ROOT / "evidence/UI_STATIC_CHECKS.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
