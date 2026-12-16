"""Source and DOM-logic regressions; these tests do not render a browser.

The optional Node harness executes the shipped JavaScript against a small DOM
model built from the shipped HTML and uses real analyzer outputs. It verifies
state transitions and generated attributes, not layout, native focus behavior,
screen-reader behavior, or browser API compatibility.
"""
from copy import deepcopy
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from ipc_casebook.engine import analyze_capture, compare_analyses
from ipc_casebook.examples import get_example


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


class DocumentModel(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, source):
        super().__init__()
        self.root = {"tag": "document", "attributes": {}, "children": []}
        self.stack = [self.root]
        self.elements = []
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        element = {"tag": tag, "attributes": dict(attributes), "children": []}
        self.stack[-1]["children"].append(element)
        self.elements.append(element)
        if tag not in self.VOID:
            self.stack.append(element)

    def handle_endtag(self, tag):
        if len(self.stack) > 1 and self.stack[-1]["tag"] == tag:
            self.stack.pop()

    def handle_data(self, data):
        self.stack[-1]["children"].append(data)


HARNESS = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
let document;
const dataKey = name => name.slice(5).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.attributes = {}; this.children = [];
    this.dataset = {}; this.style = {}; this.listeners = {}; this.parentNode = null;
    this.hidden = false; this.disabled = false; this.checked = false; this.open = false;
    this._text = ''; this._value = undefined; this.tabIndex = -1;
  }
  setAttribute(name, value) {
    value = String(value ?? ''); this.attributes[name] = value;
    if (name.startsWith('data-')) this.dataset[dataKey(name)] = value;
    if (['hidden', 'disabled', 'checked', 'open'].includes(name)) this[name] = true;
    if (name === 'tabindex') this.tabIndex = Number(value);
    if (name === 'value') this._value = value;
  }
  getAttribute(name) { return name.startsWith('data-') ? this.dataset[dataKey(name)] ?? null : this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  get className() { return this.attributes.class || ''; }
  set className(value) { this.attributes.class = value; }
  get value() {
    if (this.tagName !== 'SELECT') return this._value ?? '';
    const options = this.querySelectorAll('option');
    return this._value === undefined ? options[0]?.value || '' : options.find(option => option.value === this._value)?.value || '';
  }
  set value(value) { this._value = String(value); }
  get textContent() { return this._text + this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  append(...children) {
    for (let child of children) {
      if (typeof child === 'string') { const text = new Element('#text'); text._text = child; child = text; }
      child.parentNode = this; this.children.push(child);
    }
  }
  prepend(child) { child.parentNode = this; this.children.unshift(child); }
  replaceChildren(...children) {
    for (const child of this.children) {
      if (document && child.contains(document.activeElement)) document.activeElement = document.body;
      child.parentNode = null;
    }
    this.children = []; this._text = '';
    if (this.tagName === 'SELECT') this._value = undefined;
    this.append(...children);
  }
  contains(element) { return !!element && (element === this || this.children.some(child => child.contains(element))); }
  get isConnected() { return this === document?.root || !!this.parentNode?.isConnected; }
  matches(selector) {
    const tag = selector.match(/^[a-z][\w-]*/i)?.[0];
    if (tag && this.tagName !== tag.toUpperCase()) return false;
    const id = selector.match(/#([\w-]+)/)?.[1];
    if (id && this.getAttribute('id') !== id) return false;
    const classes = [...selector.matchAll(/\.([\w-]+)/g)].map(match => match[1]);
    if (classes.some(name => !this.className.split(/\s+/).includes(name))) return false;
    for (const match of selector.matchAll(/\[([\w-]+)(?:="([^"]*)")?\]/g)) {
      if (this.getAttribute(match[1]) === null || (match[2] !== undefined && this.getAttribute(match[1]) !== match[2])) return false;
    }
    return true;
  }
  querySelectorAll(selector) {
    return this.children.flatMap(child => [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  closest(selector) { return this.matches(selector) ? this : this.parentNode?.closest(selector) || null; }
  addEventListener(type, handler) { (this.listeners[type] ??= []).push(handler); }
  emit(type, extra = {}) {
    const event = { type, target: this, currentTarget: this, preventDefault() {}, ...extra };
    for (const handler of this.listeners[type] || []) handler(event);
  }
  click() { if (!this.disabled) this.emit('click'); }
  focus() { if (this.isConnected && !this.disabled) document.activeElement = this; }
  select() { this.focus(); }
  scrollIntoView() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  remove() {
    if (this.contains(document.activeElement)) document.activeElement = document.body;
    if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(child => child !== this);
    this.parentNode = null;
  }
}
function build(item) {
  if (typeof item === 'string') { const text = new Element('#text'); text._text = item; return text; }
  const element = new Element(item.tag);
  for (const [name, value] of Object.entries(item.attributes)) element.setAttribute(name, value);
  element.append(...item.children.map(build)); return element;
}
const root = build(payload.html);
document = {
  root, body: root.querySelector('body'), activeElement: null,
  getElementById: id => root.querySelector('#' + id),
  querySelector: selector => root.querySelector(selector),
  querySelectorAll: selector => root.querySelectorAll(selector),
  createElement: tag => new Element(tag), createElementNS: (_, tag) => new Element(tag),
  addEventListener() {}, execCommand: () => true,
};
document.activeElement = document.body;
const location = { origin: 'http://127.0.0.1:8765', protocol: 'http:', hash: '' };
const sandbox = {
  document, URL, URLSearchParams, Headers, location, navigator: {},
  history: { replaceState() {} },
  window: { location, addEventListener() {}, setTimeout() {} },
  fetch: async () => { throw new Error('Unexpected fetch'); },
};
const marker = "document.addEventListener('DOMContentLoaded', initialize);";
let source = fs.readFileSync(payload.app, 'utf8');
assert.equal(source.split(marker).length, 2, 'Test hook must replace only the startup subscription');
source = source.replace(marker, 'globalThis.ui = { state, setAnalysis, loadRun, selectRequest, selectSpan, renderPager, renderTimeline, compareRuns, renderComparison, renderExportComparison, wireEvents, copyText };');
vm.createContext(sandbox); vm.runInContext(source, sandbox, { filename: payload.app });
const ui = sandbox.ui;
const $ = id => document.getElementById(id);
ui.state.token = 'test-session';
ui.state.runs = [payload.baseline, payload.candidate].map(analysis => ({
  run_id: analysis.run_id, label: analysis.manifest.label, source_kind: analysis.source_kind,
}));
ui.wireEvents();
const response = value => ({ ok: true, status: 200, json: async () => value });
function prepareComparison() {
  ui.setAnalysis(payload.candidate);
  $('baselineSelect').value = payload.baseline.run_id;
  $('candidateSelect').value = payload.candidate.run_id;
  $('absoluteToleranceInput').value = '1.234567'; $('relativeToleranceInput').value = '12.5';
}
(async () => {
  await (new Function('assert', 'ui', '$', 'document', 'sandbox', 'payload', 'response', 'prepareComparison',
    'return (async () => {' + payload.check + '\n})();'))(assert, ui, $, document, sandbox, payload, response, prepareComparison);
})().catch(error => { console.error(error.stack || error); process.exitCode = 1; });
"""


class UIStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = DocumentModel((ROOT / "ipc_casebook/static/index.html").read_text(encoding="utf-8"))

    def test_scrolling_regions_and_policy_errors_have_accessible_targets(self):
        ids = {element["attributes"]["id"] for element in self.document.elements if "id" in element["attributes"]}
        for element in self.document.elements:
            attrs = element["attributes"]
            for name in ("for", "aria-controls", "aria-labelledby", "aria-describedby", "aria-errormessage"):
                for target in (attrs.get(name) or "").split():
                    self.assertIn(target, ids, (name, target))
            if "table-scroll" in (attrs.get("class") or "").split():
                self.assertEqual("0", attrs.get("tabindex"))
                self.assertEqual("region", attrs.get("role"))
                self.assertTrue(attrs.get("aria-label") or attrs.get("aria-labelledby"))


@unittest.skipUnless(NODE, "Optional Node runtime unavailable; DOM-logic checks are not browser checks.")
class UIDOMLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        capture = get_example("baseline")
        baseline = analyze_capture(capture)
        candidate_capture = get_example("candidate")
        candidate = analyze_capture(candidate_capture)
        revised_candidate = analyze_capture(candidate_capture, {"budget_ns": "50000000"})
        comparison = compare_analyses(baseline, candidate, {"absolute_tolerance_ns": "1234567", "relative_tolerance": 0.125})
        unverified_capture = deepcopy(capture)
        root_span = baseline["requests"][0]["span_id"]
        for event in unverified_capture["events"]:
            if event.get("span_id") == root_span and event["event_type"] == "ipc.send.return":
                event["operation"] += "_changed"
        unverified = analyze_capture(unverified_capture)
        cls.payload = {
            "html": DocumentModel((ROOT / "ipc_casebook/static/index.html").read_text(encoding="utf-8")).root,
            "app": str(ROOT / "ipc_casebook/static/app.js"),
            "baseline": baseline, "candidate": candidate, "revised_candidate": revised_candidate,
            "comparison": comparison, "unverified": unverified,
            "unverified_request_id": baseline["requests"][0]["request_id"],
        }

    def check_javascript(self, check):
        result = subprocess.run([NODE, "-e", HARNESS], input=json.dumps({**self.payload, "check": check}),
                                text=True, capture_output=True, cwd=ROOT, timeout=20)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_runs_with_the_same_label_show_their_unique_ids(self):
        self.check_javascript("""
ui.state.runs = [
  {run_id: payload.baseline.run_id, label: 'Deferred telemetry'},
  {run_id: payload.candidate.run_id, label: 'Deferred telemetry'},
  {run_id: 'unique', label: 'Unique capture', source_kind: 'synthetic_fixture'},
];
ui.setAnalysis(payload.baseline);
for (const selectId of ['runSelect', 'baselineSelect', 'candidateSelect']) {
  const options = $(selectId).querySelectorAll('option');
  assert.deepEqual(options.map(option => option.textContent), [
    `${payload.baseline.run_id} · Deferred telemetry`,
    `${payload.candidate.run_id} · Deferred telemetry`,
    'Unique capture · synthetic',
  ]);
  assert.deepEqual(options.map(option => option.value), [payload.baseline.run_id, payload.candidate.run_id, 'unique']);
}
""")

    def test_failed_run_switch_restores_the_displayed_run(self):
        self.check_javascript("""
ui.setAnalysis(payload.baseline);
$('runSelect').value = payload.candidate.run_id;
sandbox.fetch = async () => ({ ok: false, status: 404, json: async () => ({ error: 'Capture unavailable' }) });
await assert.rejects(ui.loadRun(payload.candidate.run_id), /Capture unavailable/);
assert.equal(ui.state.analysis.run_id, payload.baseline.run_id);
assert.equal($('runSelect').value, payload.baseline.run_id);
assert.equal($('pageDescription').textContent, payload.baseline.manifest.label);
""")

    def test_new_case_resets_filters_and_reanalysis_preserves_background_selection(self):
        self.check_javascript("""
ui.setAnalysis(payload.baseline);
$('requestSearch').value = 'no-match'; $('requestFilter').value = 'errors';
ui.setAnalysis(payload.candidate);
assert.equal($('requestSearch').value, ''); assert.equal($('requestFilter').value, 'all');
assert.ok($('requestTableBody').querySelector('[aria-pressed="true"]'));
const background = payload.candidate.spans.find(span => span.linked_request_id === ui.state.selectedRequestId);
assert.ok(background, 'The real candidate fixture must include linked work');
ui.selectSpan(background.span_id);
ui.setAnalysis(payload.candidate, true);
assert.equal(ui.state.selectedSpanId, background.span_id);
assert.match($('evidenceContent').textContent, /explicitly linked background work/);
""")

    def test_unverified_pair_does_not_become_a_complete_visual_interval(self):
        self.check_javascript("""
const request = payload.unverified.requests.find(item => item.request_id === payload.unverified_request_id);
assert.ok(request.start_ns && request.end_ns);
assert.equal(request.duration_ns, null);
ui.setAnalysis(payload.unverified); ui.selectRequest(request.request_id);
const interval = $('timelineHost').querySelector('[aria-pressed="true"]');
assert.equal(interval.getAttribute('data-interval'), 'unverified');
assert.match(interval.textContent, /pair not verified/);
assert.match(interval.getAttribute('aria-label'), /pair not verified/);
assert.equal($('timelineHost').getAttribute('role'), 'region');
assert.equal($('timelineHost').querySelector('svg').getAttribute('role'), 'group');
assert.ok(interval.querySelector('.span-focus-ring'));
assert.match($('spanTableBody').textContent, /Not reported/);
""")

    def test_pagination_restores_focus_after_replacing_controls(self):
        self.check_javascript("""
const host = $('requestPager'); let page = 0;
const render = next => { page = next; ui.renderPager(host, 90, 30, page, render, 'requests'); };
render(0);
host.querySelector('[data-page-direction="next"]').focus(); document.activeElement.click();
assert.equal(page, 1);
assert.equal(document.activeElement, host.querySelector('[data-page-direction="next"]'));
assert.match(document.activeElement.getAttribute('aria-label'), /Page 2 of 3/);
document.activeElement.click();
assert.equal(page, 2);
assert.equal(document.activeElement, host.querySelector('[data-page-direction="previous"]'));
assert.equal(document.activeElement.disabled, false);
document.activeElement.click();
assert.equal(page, 1);
assert.equal(document.activeElement, host.querySelector('[data-page-direction="previous"]'));
""")

    def test_comparison_input_changes_reject_an_inflight_result(self):
        self.check_javascript("""
prepareComparison();
let deliver; let started;
const requested = new Promise(resolve => { started = resolve; });
sandbox.fetch = (path, options) => {
  assert.equal(path, '/api/v1/comparisons');
  assert.equal(JSON.parse(options.body).policy.absolute_tolerance_ns, '1234567');
  started(); return new Promise(resolve => { deliver = resolve; });
};
const pending = ui.compareRuns(); await requested;
$('relativeToleranceInput').value = '2'; $('relativeToleranceInput').emit('input');
deliver(response(payload.comparison)); await pending;
assert.equal(ui.state.comparison, null);
assert.equal($('relativeToleranceInput').value, '2');
assert.equal($('comparisonResult').hidden, true);
assert.equal($('includeComparison').disabled, true);
""")

    def test_analysis_revision_change_rejects_an_inflight_comparison(self):
        self.check_javascript("""
prepareComparison();
let deliver; let started;
const requested = new Promise(resolve => { started = resolve; });
sandbox.fetch = () => { started(); return new Promise(resolve => { deliver = resolve; }); };
const pending = ui.compareRuns(); await requested;
ui.setAnalysis(payload.revised_candidate, true);
deliver(response(payload.comparison)); await pending;
assert.equal(ui.state.analysis.analysis_id, payload.revised_candidate.analysis_id);
assert.equal(ui.state.comparison, null);
assert.equal($('includeComparison').disabled, true);
""")

    def test_saved_comparison_matches_its_exact_selectors_policy_and_revision(self):
        self.check_javascript("""
prepareComparison(); sandbox.fetch = async () => response(payload.comparison);
await ui.compareRuns();
ui.setAnalysis(payload.baseline);
assert.equal($('baselineSelect').value, payload.comparison.baseline_run_id);
assert.equal($('candidateSelect').value, payload.comparison.candidate_run_id);
assert.equal($('absoluteToleranceInput').value, '1.234567');
assert.equal($('relativeToleranceInput').value, '12.5');
assert.equal($('includeComparison').disabled, false);
ui.setAnalysis(payload.revised_candidate);
assert.equal(ui.state.comparison, null);
assert.equal($('includeComparison').disabled, true);
""")

    def test_invalid_hidden_tolerance_is_revealed_and_focused(self):
        self.check_javascript("""
prepareComparison();
const absolute = $('absoluteToleranceInput'), relative = $('relativeToleranceInput');
const details = absolute.closest('details'); details.open = false;
absolute.value = 'invalid';
await assert.rejects(ui.compareRuns(), /Absolute tolerance/);
assert.equal(absolute.getAttribute('aria-invalid'), 'true');
assert.equal(details.open, true); assert.equal(document.activeElement, absolute);
absolute.value = '0'; relative.value = 'invalid'; details.open = false;
await assert.rejects(ui.compareRuns(), /Relative tolerance/);
assert.equal(relative.getAttribute('aria-invalid'), 'true');
assert.equal(details.open, true); assert.equal(document.activeElement, relative);
""")

    def test_modal_clipboard_fallback_keeps_the_copy_target_inside_the_dialog(self):
        self.check_javascript("""
const dialog = $('detailsDialog'); dialog.open = true;
const control = document.createElement('button'); $('dialogBody').append(control); control.focus();
let copied = false;
document.execCommand = command => {
  assert.equal(command, 'copy');
  assert.ok(dialog.contains(document.activeElement));
  assert.equal(document.activeElement.value, '{"record":"literal"}'); copied = true; return true;
};
await ui.copyText('{"record":"literal"}', control);
assert.equal(copied, true); assert.equal(document.activeElement, control);
assert.equal(dialog.querySelector('textarea'), null);
""")


if __name__ == "__main__":
    unittest.main()
