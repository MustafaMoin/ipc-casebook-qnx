# UI verification and review

## Current status

The Windows release passed the real Chrome smoke suite against a fresh local store. The [browser report](../evidence/BROWSER_WINDOWS.json) records the browser version and individual outcomes. Screenshot review covered desktop, 900 px and 390 px layouts. The release adds a focusable jump from findings to the evidence note, limits long capture labels to three visible lines on phones and keeps their full text in the capture manifest.

The suite covers keyboard tabs and span selection, import, evidence inspection, comparison, recovery from errors, downloads and replay. The [supplemental Chrome check](../evidence/BROWSER_ZOOM_WINDOWS.json) used Chrome's built-in 200% page zoom in an isolated profile. It exercised keyboard evidence inspection, report download and an incompatible comparison at 640 CSS pixels.

The [axe-core and rendered contrast audit](../evidence/ACCESSIBILITY_WINDOWS.json) covered eight Chrome states with zero reported automated WCAG A/AA violations. All 67 supplementary text and icon contrast checks passed, with a minimum recorded ratio of 4.75:1. The audit also checked accessible names for incomplete timeline lanes and focusable source records. A manual screen-reader run remains open. All browser data comes from synthetic fixtures.

## What is implemented

- A responsive local investigation workspace with an explicit source/provenance banner.
- JSON capture import and exported ZIP replay through the real server.
- Six labeled example cases supplied by the backend catalog.
- Saved-run selection and analysis policy budget changes.
- Request search/filtering and paginated request/finding lists.
- Application-span SVG timelines using relative `BigInt` timestamp arithmetic, plus an equivalent keyboard-accessible span table.
- Observed findings, hypotheses, next checks, and source-record navigation.
- Original-record inspection by JSON pointer, alongside the normalized analyzer view.
- Comparison of actual API results, including sample counts, compatibility, response checks, telemetry checks, and limitations.
- Actual original JSON, HTML report, and evidence ZIP downloads.
- A deterministic explanation guide explicitly labeled as rule-based, with no external LLM call.
- Empty, loading, import error, incomplete-evidence, unavailable-metric, and inconclusive-comparison states.

The interface does not contain pre-entered benchmark values or fake upload/export actions. All analysis metrics come from the server. Labels such as synthetic, unknown, and not reported remain visible.

## Static checks completed

- JavaScript parses with Node's syntax checker.
- Literal JavaScript element references resolve to HTML IDs.
- IDs are unique and ARIA references resolve.
- Imported strings are assigned through `textContent` or text nodes, including SVG labels and raw JSON.
- The session token stays in memory; it is not placed in local storage or rendered download links.
- API locations are constrained to the same origin and the expected API path.
- Nanosecond timestamps are parsed as `BigInt`; display conversion happens after subtracting the common relative origin.
- Global capture issues do not retain an unrelated selected span's duration.
- A finding scoped to a request is labeled when a selected child interval is displayed alongside it.
- Explicitly linked asynchronous spans are included as dashed background lanes and labeled separately from nested synchronous calls. Their duration is not added to the client request interval.
- The original-capture download streams the server's preserved raw bytes; it does not pretty-print and reserialize them.
- Duplicate event IDs produce an explicit ambiguity view with exact source-pointer selection; no original record is silently chosen as authoritative.
- An indexed event lookup avoids rescanning the full capture for every source link.
- Runtime-error evidence and analysis outcome remain visible even when recorded request durations are inside budget.
- Changing the budget invalidates the current in-memory comparison until it is recomputed.
- Editing comparison inputs also clears the earlier verdict and export selection. Responses from an earlier analysis or earlier form inputs cannot replace the current result.
- A retained comparison must match the active analysis revision, and its selectors and tolerances come from the actual returned comparison policy.
- A failed run switch restores the visible selector to the investigation that remains open. Opening a new run clears stale request filters.
- An interval with recorded endpoints but no engine-reported duration stays unverified; the chart does not infer a valid pair or duration.
- The timeline exposes its interactive lanes as a labeled group. Scrollable tables and JSON previews are named keyboard targets, and lanes with a missing timestamp still have a focus indicator.
- Pager rebuilding retains the intended focus target, invalid hidden tolerance fields open their disclosure, and the legacy clipboard fallback stays inside a modal dialog.
- Large lists are bounded: requests 30 per page, spans 18 per page, findings 30 per page, quality/event detail lists 60 per page. Large JSON previews explicitly disclose truncation; exported data remains complete.

These are code-level checks, not visual or assistive-technology certification.

## Source and DOM-logic regression checks

Run the focused checks with:

```bash
python -m unittest tests.test_ui_static -v
```

One check uses Python's standard-library HTML parser to validate named scroll regions and label/ARIA targets, including error-message references. Nine checks use an optional local Node runtime to execute the shipped client against a small DOM model built from the actual HTML. The data comes from the real baseline/candidate analyzer outputs, a policy revision, and a capture whose paired event identities disagree.

The executable checks cover failed run-switch recovery, filter reset, preserved background-span selection, unverified intervals, pager focus-target selection, delayed comparison responses, saved comparison identity/policy, invalid tolerance recovery, and the modal clipboard fallback. Node-backed checks report a skip when Node is unavailable; Node is not a product runtime dependency.

The DOM model does not render CSS, implement the accessibility tree, or reproduce native browser focus and clipboard behavior. Its focus assertions check which element the client code tries to focus. Real keyboard, screen-reader, zoom, and rendering acceptance remain **NOT_RUN** until exercised in a browser.

## Optional real-browser smoke check

The production application requires only Python's standard library. Playwright is an optional development dependency for this check.

In an environment where browser installation is allowed:

```bash
python -m pip install playwright
python -m playwright install chromium
python scripts/browser_smoke.py
```

To watch the workflow:

```bash
python scripts/browser_smoke.py --headed
```

If Chromium is already installed and its executable path is known:

```bash
python scripts/browser_smoke.py --browser-executable /absolute/path/to/chromium
```

The script starts a fresh temporary **real IPC Casebook server** on loopback, opens its UI, and exercises:

1. Empty-state startup and server connection.
2. Baseline fixture analysis and persistent synthetic labeling.
3. Finding selection and original source-record inspection.
4. Keyboard tab navigation, tabular span selection, and named table-scroll focus.
5. Actual policy reanalysis and restoration of the original budget.
6. The deterministic explanation endpoint.
7. A baseline/candidate comparison with required work preserved, including a distinctly labeled background-work lane and byte-exact original JSON download. Invalid comparison tolerance must reveal and focus its field; editing a completed comparison must clear the old result until it is recomputed.
8. A fast candidate with dropped work that must fail.
9. Evidence ZIP download and ZIP reimport.
10. JSON import with markup-like source text and a long unbroken label that must remain literal and fit the layout.
11. A malformed import that must preserve the open investigation, plus a deliberately simulated run-load failure that must restore the visible selector.
12. Whole-page overflow checks at desktop, tablet, and phone widths. Horizontal scrolling inside a trace or data table is expected.
13. A separately labeled 200% CSS zoom emulation when supported. This does not replace manual browser-native zoom review.
14. Absence of browser JavaScript exceptions.

By default, it writes screenshots, the downloaded synthetic evidence ZIP, and `browser-smoke-report.json` under `browser_artifacts/`. Use `--artifacts` to choose another directory. The report records the running browser version when launch succeeds. Exit code 0 means the workflow passed, 1 means it failed after browser launch, and 2 means it could not run because the optional dependency or browser could not start. Missing prerequisites produce a **NOT_RUN** report. Do not mark the UI as browser-tested until this check actually completes and its artifacts have been inspected.

## Manual acceptance checklist

Record the browser/version, operating system, viewport, and result for each check. Use a fresh data directory so earlier cases do not hide empty-state problems.

| Check | Expected behavior | Release evidence |
| --- | --- | --- |
| First launch | Clearly explains supported input; import and examples lead to actual work | Chrome smoke passed |
| Baseline investigation | Correct API measurements, request selection, visible provenance, no ornamental “health” score | Chrome smoke passed |
| Timeline and table | Same spans and durations; missing/invalid endpoints remain incomplete, never guessed | Chrome keyboard span selection passed |
| Evidence links | Original source records resolve; exact large timestamps stay intact | Chrome smoke passed |
| Budget edit | Reanalysis changes findings; errors explain invalid input; comparison is recomputed afterward | Chrome smoke passed |
| Comparison edits and delayed responses | Earlier results clear when inputs or analysis revisions change; delayed responses cannot restore an obsolete verdict | Chrome form edit check and host delayed-response regression passed |
| Failed run switch | Selector returns to the run whose evidence remains displayed; a clear error is announced | Chrome smoke passed |
| Functional checks | Missing/dropped work is apparent even when candidate timing improves | Chrome smoke passed for dropped work |
| Different-workload comparison | Unqualified improvement verdict is withheld | Host API and Chrome built-in 200% zoom check passed |
| Incomplete capture | Quality issues and missing intervals remain visible | Host API passed; dedicated browser case pending |
| Export/replay | Downloaded ZIP reimports and preserves source labels and supported calculations | Chrome smoke passed |
| Keyboard navigation | Visible focus, tab arrows/Home/End, Enter/Space selection, accessible dialogs and close actions | Chrome smoke passed for tabs, table selection and scroll focus |
| Pagination and long details | Page changes keep focus on an enabled page control; internal tables/JSON scroll by keyboard; clipboard fallback works inside the modal | Host DOM logic passed; browser coverage includes focusable table scroll and long labels |
| Screen reader | Landmarks, headings, names, tables, status messages, and dialog announcement make sense | NOT_RUN |
| Color/contrast | Text, timeline labels and tested controls meet the audited contrast threshold | Automated and rendered-color checks passed in eight states |
| 200% browser zoom | Primary actions and source references remain reachable | Chrome built-in zoom passed with evidence navigation and HTML download |
| 900px width | Main investigation and evidence remain usable; panels stack coherently | Chrome layout test and screenshot review passed |
| 390px width | Page does not overflow; trace/table scroll inside their own containers | Chrome layout test and screenshot review passed |
| Reduced motion | No essential information depends on motion; progress does not simulate a result | NOT_RUN visually |
| Long source labels | User data wraps/truncates safely; full source remains inspectable | Chrome smoke passed; full original label available in the manifest |
| Offline analysis | After opening the local app, import/analysis/compare/export require no external service | Loopback workflow passed; offline browser mode pending |

## Distinctive design decisions

The visual treatment is an engineering casebook: warm paper surfaces, a graphite timeline, restrained green accents, and source references where decisions happen. The dominant interface is an investigation, not a collection of generic KPI cards.

The experience must remain useful when it cannot conclude. A clear “inconclusive” result with an actionable next check is part of the product, not an exception to hide.

Use the synthetic provenance banner in host demonstrations. The native QNX procedure is in [Native verification](NATIVE_VERIFICATION.md).
