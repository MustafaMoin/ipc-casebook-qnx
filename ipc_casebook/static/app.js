(() => {
  'use strict';

  const state = {
    token: null, sessionPromise: null, health: null, examples: [], runs: [], analysis: null,
    selectedRequestId: null, selectedSpanId: null, selectedFindingId: null,
    tab: 'Investigate', requestPage: 0, spanPage: 0, findingPage: 0, comparison: null,
    busy: new Map(), rawCache: new Map(), eventIndex: new Map(), loadSequence: 0,
    comparisonSequence: 0, lastExport: null
  };
  const REQUEST_PAGE_SIZE = 30;
  const SPAN_PAGE_SIZE = 18;
  const FINDING_PAGE_SIZE = 30;
  const DETAIL_PAGE_SIZE = 60;
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const $ = id => document.getElementById(id);
  const arr = value => Array.isArray(value) ? value : [];
  const str = value => value === null || value === undefined ? '' : String(value);
  const pretty = value => JSON.stringify(value, null, 2) ?? 'null';
  const human = value => str(value).replace(/[_.-]+/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
  const same = (left, right) => str(left) === str(right);

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = str(text);
    return element;
  }
  function button(text, className, handler) {
    const element = node('button', className, text);
    element.type = 'button';
    if (handler) element.addEventListener('click', handler);
    return element;
  }
  function svg(tag, attributes = {}, text) {
    const element = document.createElementNS(SVG_NS, tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, str(value));
    if (text !== undefined) element.textContent = str(text);
    return element;
  }
  function truncate(value, max = 36) { const text = str(value); return text.length > max ? text.slice(0, max - 1) + '…' : text; }
  function asBigInt(value) {
    if (!/^-?\d+$/.test(str(value))) return null;
    try { return BigInt(value); } catch (_) { return null; }
  }
  function parseDecimal(value) {
    const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(str(value));
    if (!match) return null;
    const fraction = match[3] || '';
    return { numerator: BigInt(match[2] + fraction) * (match[1] ? -1n : 1n), denominator: 10n ** BigInt(fraction.length) };
  }
  function decimalFormat(numerator, denominator, digits = 3) {
    if (!denominator) return '—';
    const negative = numerator < 0n;
    const magnitude = negative ? -numerator : numerator;
    const scale = 10n ** BigInt(digits);
    const rounded = (magnitude * scale * 2n + denominator) / (denominator * 2n);
    const whole = rounded / scale;
    const fraction = (rounded % scale).toString().padStart(digits, '0').replace(/0+$/, '');
    return (negative && rounded ? '−' : '') + whole.toString() + (fraction ? '.' + fraction : '');
  }
  function formatNs(value, options = {}) {
    const decimal = parseDecimal(value);
    if (!decimal) return options.unknown || 'Not reported';
    const magnitude = decimal.numerator < 0n ? -decimal.numerator : decimal.numerator;
    const whole = magnitude / decimal.denominator;
    let divisor = 1n, unit = 'ns';
    if (options.unit === 'ms') { divisor = 1000000n; unit = 'ms'; }
    else if (whole >= 1000000000n) { divisor = 1000000000n; unit = 's'; }
    else if (whole >= 1000000n) { divisor = 1000000n; unit = 'ms'; }
    else if (whole >= 1000n) { divisor = 1000n; unit = 'µs'; }
    return decimalFormat(decimal.numerator, decimal.denominator * divisor, options.digits ?? 3) + ' ' + unit;
  }
  function formatDeltaNs(value) {
    const decimal = parseDecimal(value);
    return decimal ? (decimal.numerator > 0n ? '+' : '') + formatNs(value) : 'Not reported';
  }
  function nsToMsInput(value) {
    const decimal = parseDecimal(value);
    if (!decimal) return '';
    return decimalFormat(decimal.numerator, decimal.denominator * 1000000n, 6).replace('−', '-');
  }
  function msToNs(value, label, allowZero = false) {
    const text = str(value).trim();
    if (!/^\d+(?:\.\d{1,6})?$/.test(text)) throw new Error(label + ' must be a nonnegative decimal with at most six digits after the decimal point.');
    const [whole, fraction = ''] = text.split('.');
    const result = BigInt(whole) * 1000000n + BigInt(fraction.padEnd(6, '0'));
    if (!allowZero && result <= 0n) throw new Error(label + ' must be greater than zero.');
    return result.toString();
  }
  function formatCount(value) { return value === null || value === undefined ? 'Not reported' : str(value); }
  function formatPercent(value) {
    if (value === null || value === undefined || value === '') return '';
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return '';
    return (numeric > 0 ? '+' : '') + numeric.toLocaleString(undefined, { maximumFractionDigits: 2 }) + '%';
  }
  function formatBytes(value) {
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return 'Size unavailable';
    if (numeric >= 1048576) return (numeric / 1048576).toFixed(2) + ' MiB';
    if (numeric >= 1024) return (numeric / 1024).toFixed(1) + ' KiB';
    return numeric + ' bytes';
  }
  function statusClass(value) {
    const normalized = str(value).toLowerCase();
    if (['pass', 'complete', 'completed', 'ok', 'success', 'successful', 'observed'].includes(normalized)) return 'pass';
    if (['fail', 'failed', 'error', 'timeout', 'critical', 'high'].includes(normalized)) return 'fail';
    if (['inconclusive', 'incomplete', 'ambiguous', 'warning', 'insufficient', 'insufficient_evidence', 'unknown'].includes(normalized)) return 'inconclusive';
    if (normalized === 'hypothesis') return 'hypothesis';
    return 'neutral';
  }
  function badge(text, category = 'neutral') { return node('span', 'badge badge-' + category, text); }
  function stateBadge(value) { return badge(human(value || 'not reported'), statusClass(value)); }
  function sourceDescription(kind) {
    if (kind === 'synthetic_fixture') return { label: 'SYNTHETIC FIXTURE', category: 'synthetic', note: 'Calculations are real; this input is simulated. It does not verify QNX runtime execution.' };
    if (kind === 'qnx_app_capture' || kind === 'external_qnx_recording') return { label: 'DECLARED QNX CAPTURE', category: 'recorded', note: 'Provenance is supplied by the collector. Inspect the manifest; this host analysis does not independently verify target execution.' };
    return { label: 'SOURCE: ' + human(kind || 'unspecified').toUpperCase(), category: 'neutral', note: 'Inspect the capture manifest and its provenance before interpreting these results.' };
  }
  function showNotice(message, type = 'success') {
    $('globalNoticeText').textContent = str(message);
    $('globalNotice').className = 'notice' + (type === 'success' ? '' : ' ' + type);
    $('globalNotice').hidden = false;
    if ($('detailsDialog').open) {
      let local = $('dialogBody').querySelector('.dialog-notice');
      if (!local) { local = node('div', 'dialog-notice'); $('dialogBody').prepend(local); }
      local.className = 'dialog-notice notice' + (type === 'success' ? '' : ' ' + type);
      local.setAttribute('role', type === 'error' ? 'alert' : 'status');
      local.textContent = str(message);
    }
  }
  function hideNotice() { $('globalNotice').hidden = true; }
  function renderBusy() {
    const tasks = [...state.busy.values()];
    $('busyLine').hidden = !tasks.length;
    if (tasks.length) $('busyText').textContent = tasks[tasks.length - 1];
  }
  async function task(label, work, control = null) {
    const id = Symbol(label); state.busy.set(id, label); renderBusy();
    const wasDisabled = control ? control.disabled : false;
    if (control) { control.disabled = true; control.setAttribute('aria-busy', 'true'); }
    try { return await work(); }
    catch (error) { showNotice(error?.message || 'The operation could not complete.', 'error'); return null; }
    finally {
      state.busy.delete(id); renderBusy();
      if (control && control.isConnected) { control.disabled = wasDisabled; control.removeAttribute('aria-busy'); }
    }
  }
  async function session() {
    if (state.token) return state.token;
    if (!state.sessionPromise) state.sessionPromise = (async () => {
      const response = await fetch('/api/v1/session', { cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'application/json' } });
      if (!response.ok) throw new Error('The local session could not start. Open the server address printed by IPC Casebook.');
      const result = await response.json();
      if (typeof result.token !== 'string' || !result.token) throw new Error('The local server returned an invalid session.');
      state.token = result.token;
      return state.token;
    })().finally(() => { state.sessionPromise = null; });
    return state.sessionPromise;
  }
  function apiPath(path) {
    const resolved = new URL(path, window.location.origin);
    if (resolved.origin !== window.location.origin || !resolved.pathname.startsWith('/api/v1/')) throw new Error('The server returned an unexpected API location.');
    return resolved.pathname + resolved.search;
  }
  async function api(path, options = {}) {
    const token = await session();
    const headers = new Headers(options.headers || {});
    headers.set('X-Casebook-Token', token);
    if (!headers.has('Accept')) headers.set('Accept', options.binary ? '*/*' : 'application/json');
    let body = options.body;
    if (options.json !== undefined) { body = JSON.stringify(options.json); headers.set('Content-Type', 'application/json'); }
    const response = await fetch(apiPath(path), { method: options.method || 'GET', headers, body, credentials: 'same-origin', cache: 'no-store', signal: options.signal });
    if (!response.ok) {
      let message = 'Local request failed (' + response.status + ').';
      try {
        const result = await response.json();
        const error = result.error || result.detail || result.message;
        if (typeof error === 'string') message = error;
        else if (error && typeof error.message === 'string') message = error.message;
        else if (error) message = pretty(error);
      } catch (_) { /* Preserve a safe status message for non-JSON failures. */ }
      if (response.status === 401 || response.status === 403) state.token = null;
      throw new Error(message);
    }
    return options.binary ? response : response.json();
  }
  const runPath = (id, suffix = '') => '/api/v1/runs/' + encodeURIComponent(str(id)) + suffix;

  function updateHash() {
    if (!state.analysis) return;
    const params = new URLSearchParams({ run: str(state.analysis.run_id), view: state.tab.toLowerCase() });
    history.replaceState(null, '', '#' + params.toString());
  }
  function showTab(name, focus = false) {
    if (!['Investigate', 'Compare', 'Evidence'].includes(name)) name = 'Investigate';
    state.tab = name;
    for (const current of ['Investigate', 'Compare', 'Evidence']) {
      const selected = current === name;
      $('tab' + current).setAttribute('aria-selected', str(selected));
      $('tab' + current).tabIndex = selected ? 0 : -1;
      $('panel' + current).hidden = !selected;
    }
    if (focus) $('tab' + name).focus();
    updateHash();
  }
  function renderRunOptions() {
    const baseline = $('baselineSelect').value;
    const candidate = $('candidateSelect').value;
    const labels = state.runs.map(run => str(run.label || run.run_id) + (run.source_kind === 'synthetic_fixture' ? ' · synthetic' : ''));
    const labelCounts = new Map();
    for (const label of labels) labelCounts.set(label, (labelCounts.get(label) || 0) + 1);
    for (const name of ['runSelect', 'baselineSelect', 'candidateSelect']) {
      $(name).replaceChildren(...state.runs.map((run, index) => {
        const label = labels[index];
        const runId = str(run.run_id);
        const option = node('option', '', labelCounts.get(label) > 1 ? `${runId} · ${label}` : label);
        option.value = runId;
        return option;
      }));
    }
    const currentId = str(state.analysis?.run_id);
    if (state.runs.some(run => same(run.run_id, currentId))) $('runSelect').value = currentId;
    const valid = id => state.runs.some(run => same(run.run_id, id));
    const defaultCandidate = state.comparison && valid(candidate) ? candidate : (valid(currentId) ? currentId : valid(candidate) ? candidate : str(state.runs.at(-1)?.run_id));
    $('candidateSelect').value = defaultCandidate;
    $('baselineSelect').value = valid(baseline) && !same(baseline, defaultCandidate) ? baseline : str(state.runs.find(run => !same(run.run_id, defaultCandidate))?.run_id || state.runs[0]?.run_id || '');
    if (state.comparison) {
      $('baselineSelect').value = str(state.comparison.baseline_run_id);
      $('candidateSelect').value = str(state.comparison.candidate_run_id);
    }
    $('compareButton').disabled = state.runs.length < 2;
    $('comparisonEmpty').querySelector('p').textContent = state.runs.length < 2 ? 'Open or import at least two captures. The example catalog includes cases for exploring valid and invalid comparisons.' : 'Choose a baseline and candidate, then run the comparison. Compatibility and correctness checks remain visible with the measurements.';
  }
  async function refreshRuns() {
    const result = await api('/api/v1/runs');
    state.runs = arr(result.runs);
    renderRunOptions();
    return state.runs;
  }
  function defaultRequest(analysis) {
    const requests = arr(analysis.requests);
    return requests.find(request => request.over_budget === true) || requests.find(isIncomplete) || requests[0] || null;
  }
  function pickDefaultSpan(request) {
    if (!request) return null;
    const spans = arr(request.spans);
    return spans.find(span => same(span.span_id, request.span_id)) || spans[0] || null;
  }
  function comparisonIncludesAnalysis(comparison, analysis = state.analysis) {
    return !!comparison && !!analysis?.analysis_id && ['baseline', 'candidate'].some(prefix =>
      same(comparison[prefix + '_run_id'], analysis.run_id) && same(comparison[prefix + '_analysis_id'], analysis.analysis_id));
  }
  function setAnalysis(analysis, preserveSelection = false) {
    if (!analysis || !analysis.run_id || !analysis.manifest) throw new Error('The server returned an incomplete analysis.');
    state.comparisonSequence++;
    if (!comparisonIncludesAnalysis(state.comparison, analysis)) state.comparison = null;
    state.analysis = analysis;
    state.eventIndex = new Map();
    for (const event of arr(analysis.events)) {
      const key = str(event.event_id);
      if (!state.eventIndex.has(key)) state.eventIndex.set(key, []);
      state.eventIndex.get(key).push(event);
    }
    const retained = preserveSelection ? arr(analysis.requests).find(request => same(request.request_id, state.selectedRequestId)) : null;
    const request = retained || defaultRequest(analysis);
    state.selectedRequestId = request?.request_id ?? null;
    const priorSpan = preserveSelection ? currentSpans().find(span => same(span.span_id, state.selectedSpanId)) : null;
    state.selectedSpanId = (priorSpan || pickDefaultSpan(request))?.span_id ?? null;
    state.selectedFindingId = null;
    if (!preserveSelection) { $('requestSearch').value = ''; $('requestFilter').value = 'all'; }
    const requestPosition = filteredRequests().findIndex(item => same(item.request_id, state.selectedRequestId));
    const spanPosition = currentSpans().findIndex(item => same(item.span_id, state.selectedSpanId));
    state.requestPage = Math.max(0, Math.floor(requestPosition / REQUEST_PAGE_SIZE));
    state.spanPage = Math.max(0, Math.floor(spanPosition / SPAN_PAGE_SIZE));
    state.findingPage = 0; state.lastExport = null;
    renderAnalysis();
    updateHash();
  }
  async function loadRun(id, preserveSelection = false) {
    const sequence = ++state.loadSequence;
    try {
      const analysis = await api(runPath(id));
      if (sequence !== state.loadSequence) return;
      setAnalysis(analysis, preserveSelection);
    } catch (error) {
      if (sequence === state.loadSequence) $('runSelect').value = str(state.analysis?.run_id);
      throw error;
    }
  }
  function currentRequest() { return arr(state.analysis?.requests).find(request => same(request.request_id, state.selectedRequestId)) || null; }
  function currentSpans() {
    const request = currentRequest();
    if (!request) return [];
    const nested = arr(request.spans).length ? request.spans : arr(state.analysis?.spans).filter(span => same(span.request_id, request.request_id));
    const background = arr(state.analysis?.spans).filter(span => span.linked_request_id !== null && span.linked_request_id !== undefined && same(span.linked_request_id, request.request_id));
    const seen = new Set();
    return [...nested, ...background].filter(span => {
      const key = JSON.stringify([span.span_id, span.producer_id]);
      if (seen.has(key)) return false;
      seen.add(key); return true;
    });
  }
  function isBackgroundSpan(span, request = currentRequest()) {
    if (!span || !request || span.linked_request_id === null || span.linked_request_id === undefined || !same(span.linked_request_id, request.request_id) || same(span.span_id, request.span_id)) return false;
    return !span.parent_span_id || !arr(request.spans).some(parent => same(parent.span_id, span.parent_span_id));
  }
  function currentSpan() { return currentSpans().find(span => same(span.span_id, state.selectedSpanId)) || null; }
  function currentFinding() {
    const findings = arr(state.analysis?.findings);
    const selected = findings.find(finding => same(finding.finding_id, state.selectedFindingId));
    if (selected) return selected;
    const exact = findings.find(finding => state.selectedSpanId !== null && same(finding.span_id, state.selectedSpanId));
    if (exact) return exact;
    const span = currentSpan();
    if (isBackgroundSpan(span)) return null;
    if (span && span.parent_span_id) return findings.find(finding => finding.rule_id === 'R002' && same(finding.request_id, state.selectedRequestId)) || null;
    return findings.find(finding => state.selectedRequestId !== null && same(finding.request_id, state.selectedRequestId)) || null;
  }
  function isIncomplete(request) { return request.duration_ns === null || request.duration_ns === undefined || ['incomplete', 'inconclusive', 'ambiguous', 'unpaired'].includes(str(request.status)); }
  function isError(request) { return ['error', 'fail', 'failed', 'timeout'].includes(str(request.status)); }
  function requestBadge(request) {
    if (isIncomplete(request)) return badge('Incomplete', 'inconclusive');
    if (isError(request)) return badge(human(request.status), 'fail');
    if (request.over_budget === true) return badge('Over budget', 'fail');
    if (request.over_budget === false) return badge('Within budget', 'pass');
    return stateBadge(request.status);
  }
  function renderAnalysis() {
    const analysis = state.analysis;
    $('workspace').hidden = !analysis;
    $('emptyState').hidden = !!analysis;
    if (!analysis) return;
    $('pageTitle').textContent = 'Trace the request. Verify the change.';
    $('pageDescription').textContent = analysis.manifest.label || 'An investigation backed by capture records.';
    $('pageDescription').title = analysis.manifest.label || '';
    const source = sourceDescription(analysis.source_kind || analysis.manifest.source_kind);
    $('sourceBadge').className = 'badge badge-' + source.category;
    $('sourceBadge').textContent = source.label;
    $('provenanceBanner').className = 'provenance-banner ' + source.category;
    $('provenanceBanner').replaceChildren(node('strong', '', source.label), node('span', '', source.note));
    $('runIdentity').textContent = str(analysis.run_id) + ' · ' + [analysis.manifest.target?.os, analysis.manifest.target?.version, analysis.manifest.target?.architecture].filter(Boolean).join(' ');
    $('budgetInput').value = nsToMsInput(analysis.policy?.budget_ns ?? analysis.summary?.budget_ns);
    $('budgetInput').removeAttribute('aria-invalid');
    $('absoluteToleranceInput').value = nsToMsInput(analysis.policy?.absolute_tolerance_ns);
    $('relativeToleranceInput').value = analysis.policy?.relative_tolerance === undefined ? '' : str(Number(analysis.policy.relative_tolerance) * 100);
    for (const id of ['absoluteToleranceInput', 'relativeToleranceInput']) $(id).removeAttribute('aria-invalid');
    renderRunOptions(); renderStats(); renderRequestTable(); renderTimeline(); renderFindings(); renderEvidenceRail();
    renderFunctional($('functionalContent'), analysis.functional, analysis.execution);
    renderEvidenceTab(); renderComparison(); showTab(state.tab);
  }
  function renderStats() {
    const summary = state.analysis.summary || {};
    const stats = [
      ['Requests', summary.total_requests, false],
      ['Complete', summary.complete_requests, false],
      ['Budget misses', summary.budget_misses, Number(summary.budget_misses) > 0],
      ['Median', formatNs(summary.median_ns), false]
    ];
    if (Number(summary.error_requests) > 0) stats.push(['Request errors', summary.error_requests, true]);
    if (Number(summary.runtime_errors) > 0) stats.push(['Runtime errors', summary.runtime_errors, true]);
    $('analysisStats').replaceChildren(...stats.map(([label, value, risk]) => {
      const item = node('div', 'stat' + (risk ? ' risk' : ''));
      item.append(node('strong', '', formatCount(value)), node('span', '', label));
      return item;
    }));
    const outcome = node('div', 'stat'); outcome.append(stateBadge(summary.state || 'inconclusive'), node('span', '', 'Analysis outcome')); $('analysisStats').append(outcome);
    const quality = state.analysis.quality || {};
    const issues = arr(quality.issues);
    const issueCount = quality.issue_count ?? issues.length;
    $('qualityButton').textContent = 'Capture checks: ' + human(quality.state || 'unknown') + ' · ' + issueCount + ' issue' + (issueCount === 1 ? '' : 's') + ' ↗';
  }
  function filteredRequests() {
    const query = $('requestSearch').value.trim().toLowerCase();
    const filter = $('requestFilter').value;
    return arr(state.analysis?.requests).filter(request => {
      const matchesSearch = !query || [request.request_id, request.operation, request.process_name].some(value => str(value).toLowerCase().includes(query));
      const matchesFilter = filter === 'all' || (filter === 'over' && request.over_budget === true) || (filter === 'incomplete' && isIncomplete(request)) || (filter === 'errors' && isError(request));
      return matchesSearch && matchesFilter;
    });
  }
  function renderPager(host, total, pageSize, current, onChange, label = 'results') {
    const pages = Math.ceil(total / pageSize);
    const focusedDirection = host.contains(document.activeElement) ? document.activeElement.dataset.pageDirection : null;
    host.hidden = pages <= 1;
    host.replaceChildren();
    if (pages <= 1) return;
    host.setAttribute('role', 'navigation');
    host.setAttribute('aria-label', human(label) + ' pagination');
    const previous = button('← Previous', '', () => onChange(current - 1));
    const next = button('Next →', '', () => onChange(current + 1));
    previous.dataset.pageDirection = 'previous'; next.dataset.pageDirection = 'next';
    const position = 'Page ' + (current + 1) + ' of ' + pages;
    previous.setAttribute('aria-label', 'Previous ' + label + ' page. ' + position + '.');
    next.setAttribute('aria-label', 'Next ' + label + ' page. ' + position + '.');
    previous.disabled = current <= 0; next.disabled = current >= pages - 1;
    host.append(previous, node('span', '', position), next);
    if (focusedDirection) {
      const preferred = focusedDirection === 'previous' ? previous : next;
      const fallback = focusedDirection === 'previous' ? next : previous;
      (preferred.disabled ? fallback : preferred).focus({ preventScroll: true });
    }
  }
  function renderRequestTable() {
    const requests = filteredRequests();
    const total = arr(state.analysis?.requests).length;
    state.requestPage = Math.min(state.requestPage, Math.max(0, Math.ceil(requests.length / REQUEST_PAGE_SIZE) - 1));
    $('requestCount').textContent = requests.length + ' shown / ' + total + ' in capture';
    const body = $('requestTableBody'); body.replaceChildren();
    if (!requests.length) {
      const row = node('tr'); const cell = node('td', 'empty-cell', total ? 'No requests match this filter.' : 'No analyzable request spans were reported. Inspect capture quality and source records.'); cell.colSpan = 4; row.append(cell); body.append(row);
    }
    for (const request of requests.slice(state.requestPage * REQUEST_PAGE_SIZE, (state.requestPage + 1) * REQUEST_PAGE_SIZE)) {
      const selected = same(request.request_id, state.selectedRequestId);
      const row = node('tr', selected ? 'is-selected' : '');
      const name = node('td'); const select = button(request.request_id, 'row-select', () => { selectRequest(request.request_id); $('requestTableBody').querySelector('button[aria-pressed="true"]')?.focus(); });
      select.setAttribute('aria-pressed', str(selected)); name.append(select, node('div', 'row-subtitle', request.process_name || 'Process not provided'));
      const elapsed = node('td', 'numeric', formatNs(request.duration_ns)); elapsed.title = request.duration_ns === null ? 'No complete interval' : str(request.duration_ns) + ' ns';
      const outcome = node('td'); outcome.append(requestBadge(request));
      row.append(name, node('td', '', request.operation || 'Not provided'), elapsed, outcome); body.append(row);
    }
    renderPager($('requestPager'), requests.length, REQUEST_PAGE_SIZE, state.requestPage, page => { state.requestPage = page; renderRequestTable(); }, 'requests');
  }
  function selectRequest(id) {
    const request = arr(state.analysis?.requests).find(item => same(item.request_id, id));
    if (!request) return;
    state.selectedRequestId = request.request_id; state.selectedSpanId = pickDefaultSpan(request)?.span_id ?? null; state.selectedFindingId = null; state.spanPage = 0; state.findingPage = 0;
    renderRequestTable(); renderTimeline(); renderFindings(); renderEvidenceRail();
  }
  function selectSpan(id, clearFinding = true) {
    state.selectedSpanId = id;
    if (clearFinding) state.selectedFindingId = null;
    const position = currentSpans().findIndex(span => same(span.span_id, id));
    if (position >= 0) state.spanPage = Math.floor(position / SPAN_PAGE_SIZE);
    renderTimeline(); renderEvidenceRail(); renderFindings();
  }
  function renderTimeline() {
    const request = currentRequest(); const host = $('timelineHost'); host.replaceChildren();
    const table = $('spanTableBody'); table.replaceChildren();
    const spans = currentSpans();
    const backgroundPresent = spans.some(span => isBackgroundSpan(span, request));
    $('timelineSemantics').textContent = backgroundPresent ? 'Dashed purple lanes are explicitly linked background work, not synchronous child waits. The budget marker applies only to the client request. These durations are not additive.' : 'Elapsed application intervals include possible scheduling and waiting. Nested durations are not additive.';
    if (!request || !spans.length) {
      $('timelineTitle').textContent = request ? 'No linked spans for this request.' : 'No request selected.';
      $('timelineSubtitle').textContent = 'Use the request list or inspect capture-quality issues.';
      host.append(node('div', 'timeline-empty', 'A valid start/end pair and linked source records are needed to draw an interval.'));
      $('spanPager').hidden = true;
      const row = node('tr'), cell = node('td', 'empty-cell', 'No linked spans available.'); cell.colSpan = 6; row.append(cell); table.append(row); return;
    }
    $('timelineTitle').textContent = 'Request ' + str(request.request_id);
    $('timelineSubtitle').textContent = (request.operation || 'Application request') + ' · ' + formatNs(request.duration_ns) + ' elapsed · budget ' + formatNs(request.budget_ns || state.analysis.policy?.budget_ns);
    state.spanPage = Math.min(state.spanPage, Math.max(0, Math.ceil(spans.length / SPAN_PAGE_SIZE) - 1));
    const visible = spans.slice(state.spanPage * SPAN_PAGE_SIZE, (state.spanPage + 1) * SPAN_PAGE_SIZE);
    const starts = spans.map(span => asBigInt(span.start_ns)).filter(value => value !== null);
    const ends = spans.map(span => asBigInt(span.end_ns)).filter(value => value !== null);
    if (!starts.length) {
      host.append(node('div', 'timeline-empty', 'No valid start timestamps. Timing claims are unavailable for these spans.'));
    } else {
      const minimum = starts.reduce((a,b) => a < b ? a : b);
      const maximum = [...starts, ...ends].reduce((a,b) => a > b ? a : b);
      const actualRange = maximum - minimum;
      const range = actualRange > 0n ? actualRange : 1n;
      const left = 181, right = 875, width = right - left, rowHeight = 52, top = 71, height = top + visible.length * rowHeight + 37;
      const x = time => left + Number((time - minimum) * 1000000n / range) / 1000000 * width;
      const chart = svg('svg', { viewBox: '0 0 935 ' + height, role: 'group', 'aria-labelledby': 'activeTimelineTitle', 'aria-describedby': 'activeTimelineDescription' });
      chart.append(svg('title', { id: 'activeTimelineTitle' }, 'Application spans for request ' + str(request.request_id)), svg('desc', { id: 'activeTimelineDescription' }, 'Relative application intervals from captured events. Use the span table below for complete values and keyboard selection. This chart does not show exact kernel states.'));
      for (let i = 0; i <= 4; i++) {
        const offset = actualRange * BigInt(i) / 4n;
        const position = left + width * i / 4;
        chart.append(svg('line', { x1: position, y1: 42, x2: position, y2: height - 34, stroke: '#31473b', 'stroke-width': 1 }));
        chart.append(svg('text', { x: position, y: 26, fill: '#b4c5b5', 'font-family': 'ui-monospace,monospace', 'font-size': 10, 'text-anchor': i === 4 ? 'end' : 'start' }, formatNs(offset.toString())));
      }
      const rootStart = asBigInt(request.start_ns), budget = asBigInt(request.budget_ns || state.analysis.policy?.budget_ns);
      if (rootStart !== null && budget !== null && budget >= 0n) {
        const limit = rootStart + budget;
        if (limit >= minimum && limit <= maximum && actualRange > 0n) {
          const marker = x(limit);
          chart.append(svg('line', { x1: marker, y1: 38, x2: marker, y2: height - 34, stroke: '#e7bd76', 'stroke-dasharray': '5 5', 'stroke-width': 1.4 }));
          chart.append(svg('text', { x: Math.min(marker + 7, right - 120), y: 52, fill: '#e9c489', 'font-size': 9, 'font-family': 'ui-monospace,monospace' }, formatNs(budget.toString()) + ' client budget'));
        }
      }
      visible.forEach((span, index) => {
        const y = top + index * rowHeight;
        const start = asBigInt(span.start_ns), end = asBigInt(span.end_ns);
        const reportedDuration = parseDecimal(span.duration_ns);
        const complete = start !== null && end !== null && end >= start && reportedDuration !== null && reportedDuration.numerator >= 0n;
        const selected = same(span.span_id, state.selectedSpanId);
        const isRoot = same(span.span_id, request.span_id);
        const background = isBackgroundSpan(span, request);
        const label = span.process_name || span.producer_id || span.span_id;
        const intervalText = start === null ? 'start timestamp unavailable'
          : complete ? formatNs(span.duration_ns)
          : end === null ? 'end missing'
          : end < start ? 'invalid interval' : 'pair not verified';
        chart.append(svg('text', { x: 12, y: y + 11, fill: '#eef4e8', 'font-size': 11, 'font-family': 'system-ui,sans-serif' }, truncate(label, 25)));
        chart.append(svg('text', { x: 12, y: y + 27, fill: background ? '#c9bee7' : '#aebfaf', 'font-size': 9, 'font-family': 'ui-monospace,monospace' }, truncate((background ? 'DEFERRED · ' : '') + (span.operation || span.span_id), 25)));
        chart.append(svg('line', { x1: left, y1: y + 39, x2: right, y2: y + 39, stroke: '#31473b', 'stroke-dasharray': '2 6' }));
        const group = svg('g', { class: 'span-hit', role: 'button', tabindex: 0, 'data-relation': background ? 'background' : isRoot ? 'request' : 'nested', 'data-interval': complete ? 'complete' : 'unverified', 'aria-pressed': str(selected), 'aria-label': str(label) + ', ' + (background ? 'linked background work, ' : '') + (span.operation || 'span') + ', ' + intervalText + ', ' + human(span.status) + '. Select evidence.' });
        group.append(svg('title', {}, str(span.span_id) + ': ' + str(span.duration_ns ?? 'unknown') + ' ns; ' + human(span.status)));
        group.append(svg('rect', { x: left - 5, y: y - 7, width: right - left + 45, height: 41, rx: 5, class: 'span-focus-ring' }));
        if (start !== null) {
          const startX = x(start);
          const endX = complete ? x(end) : Math.min(startX + 35, right);
          const barWidth = Math.max(4, endX - startX);
          const fill = !complete ? '#a88e67' : selected ? '#e0bd83' : background ? '#aaa1c4' : isRoot ? '#bad4be' : '#739782';
          group.append(svg('rect', { x: startX, y: y - 2, width: barWidth, height: 29, rx: 4, fill, stroke: selected ? '#fff0c8' : !complete ? '#e1bc80' : background ? '#d6c8f2' : 'none', 'stroke-width': selected ? 1.8 : 1.2, 'stroke-dasharray': !complete || background ? '4 3' : '', class: 'span-bar' }));
          const fitsInside = barWidth > 100;
          const labelX = fitsInside ? startX + 10 : Math.min(endX + 8, right + 5);
          group.append(svg('text', { x: labelX, y: y + 17, fill: fitsInside ? '#14291c' : '#c8d6c7', 'font-family': 'ui-monospace,monospace', 'font-size': 10 }, intervalText));
        } else group.append(svg('text', { x: left, y: y + 17, fill: '#e1bd86', 'font-size': 10, 'font-family': 'ui-monospace,monospace' }, intervalText));
        const choose = () => selectSpan(span.span_id);
        group.addEventListener('click', choose);
        group.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); choose(); $('timelineHost').querySelector('[aria-pressed="true"]')?.focus(); } });
        chart.append(group);
      });
      chart.append(svg('text', { x: left, y: height - 10, fill: '#a5b9a7', 'font-size': 9, 'font-family': 'ui-monospace,monospace' }, 'Relative capture timestamps · inspect source and clock validation'));
      host.append(chart);
    }
    for (const span of visible) {
      const selected = same(span.span_id, state.selectedSpanId);
      const row = node('tr', selected ? 'is-selected' : '');
      const identity = node('td'); const select = button(span.span_id, 'row-select', () => { selectSpan(span.span_id); $('spanTableBody').querySelector('button[aria-pressed="true"]')?.focus(); }); select.setAttribute('aria-pressed', str(selected));
      identity.append(select, node('div', 'row-subtitle', span.process_name || span.producer_id || 'Participant not provided'));
      const status = node('td'); status.append(stateBadge(span.status));
      const relation = node('td'); relation.append(isBackgroundSpan(span, request) ? badge('Linked background', 'hypothesis') : badge(same(span.span_id, request.span_id) ? 'Client request' : 'Nested call', 'neutral'));
      const evidence = node('td');
      if (arr(span.event_ids).length) evidence.append(button(arr(span.event_ids).length + ' source events ↗', 'text-button', () => openEventList(span.event_ids, 'Span source events')));
      else evidence.textContent = 'No linked records';
      row.append(identity, node('td', '', span.operation || 'Not provided'), relation, node('td', 'numeric', formatNs(span.duration_ns)), status, evidence); table.append(row);
    }
    renderPager($('spanPager'), spans.length, SPAN_PAGE_SIZE, state.spanPage, page => { state.spanPage = page; renderTimeline(); }, 'spans');
  }
  function chooseFinding(finding) {
    const request = arr(state.analysis?.requests).find(item => same(item.request_id, finding.request_id));
    if (request) {
      state.selectedRequestId = request.request_id;
      state.selectedSpanId = currentSpans().some(span => same(span.span_id, finding.span_id)) ? finding.span_id : pickDefaultSpan(request)?.span_id ?? null;
      const position = currentSpans().findIndex(span => same(span.span_id, state.selectedSpanId)); state.spanPage = Math.max(0, Math.floor(position / SPAN_PAGE_SIZE));
      if (!filteredRequests().some(item => same(item.request_id, request.request_id))) { $('requestSearch').value = ''; $('requestFilter').value = 'all'; }
      const requestPosition = filteredRequests().findIndex(item => same(item.request_id, request.request_id));
      state.requestPage = Math.max(0, Math.floor(requestPosition / REQUEST_PAGE_SIZE));
    } else {
      state.selectedRequestId = null; state.selectedSpanId = null; state.spanPage = 0;
    }
    state.selectedFindingId = finding.finding_id;
    renderRequestTable(); renderTimeline(); renderFindings(); renderEvidenceRail();
    $('findingList').querySelector('[aria-pressed="true"]')?.focus();
  }
  function renderFindings() {
    const all = $('allFindingsToggle').checked;
    const findings = arr(state.analysis?.findings).filter(finding => all || !finding.request_id || same(finding.request_id, state.selectedRequestId));
    const list = $('findingList'); list.replaceChildren();
    state.findingPage = Math.min(state.findingPage, Math.max(0, Math.ceil(findings.length / FINDING_PAGE_SIZE) - 1));
    renderPager($('findingPager'), findings.length, FINDING_PAGE_SIZE, state.findingPage, page => { state.findingPage = page; renderFindings(); }, 'findings');
    if (!findings.length) { list.append(node('div', 'empty-block', all ? 'No findings were returned under this analysis policy. Check the capture scope and quality before drawing a broader conclusion.' : 'No findings for this request. Turn on “All requests” to inspect the rest of the capture.')); return; }
    const selected = currentFinding();
    for (const finding of findings.slice(state.findingPage * FINDING_PAGE_SIZE, (state.findingPage + 1) * FINDING_PAGE_SIZE)) {
      const control = button('', 'finding-row' + (same(finding.finding_id, selected?.finding_id) ? ' is-selected' : ''), () => chooseFinding(finding));
      control.setAttribute('aria-pressed', str(same(finding.finding_id, selected?.finding_id)));
      const content = node('span'); content.append(node('span', 'finding-title', finding.title || human(finding.rule_id)), node('span', 'finding-observation', finding.observation || 'Inspect the source records.'));
      const meta = node('span', 'finding-meta');
      meta.append(badge(human(finding.evidence_class || 'not classified'), statusClass(finding.evidence_class)), stateBadge(finding.state));
      if (finding.request_id) meta.append(node('span', 'mono muted', finding.request_id)); content.append(meta);
      control.append(node('span', 'rule-pill', finding.rule_id || 'Rule'), content); list.append(control);
    }
  }
  function sourceReference(event) {
    const source = event?.source_ref || {};
    if (source.json_pointer) return (source.source_file || 'capture.json') + ' ' + source.json_pointer;
    if (source.raw_line !== undefined && source.raw_line !== null) return (source.source_file || 'capture') + ':' + source.raw_line;
    if (source.record_index !== undefined) return (source.source_file || 'capture') + ' record ' + source.record_index;
    return source.source_file || 'Source reference not provided';
  }
  function eventsById(id, analysis = state.analysis) { return analysis === state.analysis ? state.eventIndex.get(str(id)) || [] : arr(analysis?.events).filter(event => same(event.event_id, id)); }
  function eventById(id, analysis = state.analysis) { const matches = eventsById(id, analysis); return matches.length === 1 ? matches[0] : null; }
  function eventReferenceById(id) { const matches = eventsById(id); return matches.length > 1 ? matches.length + ' records share this ID; inspect their source pointers.' : sourceReference(matches[0]); }
  function renderEvidenceRail() {
    const host = $('evidenceContent'); host.replaceChildren();
    const finding = currentFinding(); const span = currentSpan(); const request = currentRequest();
    if (!span && !finding) { host.append(node('p', 'subtle-copy', 'Select a request, span, or finding to inspect its supporting evidence.')); return; }
    const title = span ? (span.process_name || span.operation || span.span_id) : finding.title;
    host.append(node('h3', 'selected-title', title));
    if (span) {
      host.append(node('div', 'selected-operation mono', [span.operation, span.span_id].filter(Boolean).join(' · ')));
      const measure = node('div', 'measurement');
      measure.append(node('div', 'measurement-value', formatNs(span.duration_ns)), node('span', 'measurement-context', 'Exact duration: ' + (span.duration_ns === null || span.duration_ns === undefined ? 'not available' : str(span.duration_ns) + ' ns')));
      if (span.start_ns !== null && span.start_ns !== undefined) measure.append(node('span', 'measurement-context', 'Start: ' + str(span.start_ns) + ' ns · End: ' + (span.end_ns === null || span.end_ns === undefined ? 'missing' : str(span.end_ns) + ' ns')));
      host.append(measure);
    }
    const appendBlock = (label, text, category) => {
      const block = node('div', 'evidence-block');
      if (category) block.append(badge(label, category)); else block.append(node('h4', '', label));
      block.append(node('p', '', text)); host.append(block);
    };
    const classification = finding?.evidence_class || (span?.duration_ns !== null && span?.duration_ns !== undefined ? 'observed' : 'insufficient_evidence');
    appendBlock(human(classification), finding?.observation || (span?.duration_ns !== null && span?.duration_ns !== undefined ? 'The analyzer reports this application span from its linked start and end events. Its duration is elapsed time, not a CPU measurement.' : 'A complete, valid interval was not established for this selection.'), statusClass(classification));
    appendBlock('Hypothesis', finding?.hypothesis || 'No additional causal hypothesis is reported for this selection.', 'hypothesis');
    appendBlock('Next engineering check', finding?.next_check || 'Inspect the source events and capture context before changing the application.');
    if (finding && span && !same(finding.span_id, span.span_id)) appendBlock('Finding scope', 'The selected span is part of the finding for request ' + str(finding.request_id) + '. Its measured interval is shown above; the finding may summarize several linked intervals.');
    if (isBackgroundSpan(span, request)) appendBlock('Relationship', 'This span is explicitly linked background work for request ' + str(request.request_id) + '. It is shown for work completion context, not as a synchronous child wait or an addition to the client request duration.');
    if (finding?.limitations) {
      const limitations = Array.isArray(finding.limitations) ? finding.limitations : [finding.limitations];
      if (limitations.length) appendBlock('Limits of this finding', limitations.map(str).join(' '));
    }
    const ids = arr(finding?.event_ids).length ? finding.event_ids : arr(span?.event_ids).length ? span.event_ids : arr(request?.event_ids);
    const references = node('div', 'evidence-block'); references.append(node('h4', '', 'Source records'));
    const list = node('ul', 'evidence-event-list');
    for (const id of ids.slice(0, 12)) {
      const event = eventById(id); const item = node('li');
      const control = button('', 'evidence-event-button', () => openRawEvent(id));
      control.append(node('span', '', id), node('span', '', event ? human(event.event_type) : 'Inspect record'));
      item.append(control, node('span', 'event-reference', eventReferenceById(id))); list.append(item);
    }
    references.append(list);
    if (!ids.length) references.append(node('p', 'subtle-copy', 'No source event IDs were attached to this selection.'));
    if (ids.length > 12) references.append(button('Inspect all ' + ids.length + ' source events ↗', 'text-button', () => openEventList(ids, 'Finding source events')));
    host.append(references);
  }
  function renderFunctional(host, functional, execution = null) {
    host.replaceChildren();
    const source = functional || {};
    const overall = node('div', 'functional-state'); overall.append(node('span', '', 'Overall'), stateBadge(source.state || 'inconclusive')); host.append(overall);
    for (const [key, label] of [['responses', 'Responses'], ['telemetry', 'Telemetry work']]) {
      const result = source[key];
      const row = node('div', 'functional-state'); row.append(node('span', '', label), stateBadge(result?.state || (typeof result === 'string' ? result : 'inconclusive'))); host.append(row);
      if (result && typeof result === 'object') {
        const details = node('details', 'functional-details'); const text = pretty(result);
        details.append(node('summary', '', 'Inspect reported ' + label.toLowerCase() + ' checks'));
        if (text.length > 90000) details.append(node('p', 'subtle-copy', 'Preview limited to 90,000 characters. The exported analysis contains the complete functional evidence.'));
        details.append(jsonPreview(text.length > 90000 ? text.slice(0, 90000) + '\n… [preview truncated]' : text, label + ' checks')); host.append(details);
      }
    }
    if (execution && typeof execution === 'object') {
      const states = execution.state ? [['Recorded runtime', execution.state]] : [['Baseline runtime', execution.baseline_state], ['Candidate runtime', execution.candidate_state]];
      for (const [label, value] of states) {
        if (value === undefined) continue;
        const row = node('div', 'functional-state'); row.append(node('span', '', label), stateBadge(value)); host.append(row);
      }
      const details = node('details', 'functional-details'); const text = pretty(execution);
      details.append(node('summary', '', 'Inspect recorded runtime checks'), jsonPreview(text.length > 90000 ? text.slice(0, 90000) + '\n… [preview truncated; full data in export]' : text, 'Recorded runtime checks')); host.append(details);
    }
  }
  function invalidateComparison(message = '') {
    state.comparisonSequence++;
    state.comparison = null;
    renderComparison();
    if (message) $('comparisonEmpty').querySelector('p').textContent = message;
  }
  function renderComparison() {
    const comparison = state.comparison;
    $('comparisonResult').hidden = !comparison;
    $('comparisonEmpty').hidden = !!comparison;
    if (!comparison) { renderExportComparison(); return; }
    $('baselineSelect').value = str(comparison.baseline_run_id);
    $('candidateSelect').value = str(comparison.candidate_run_id);
    $('absoluteToleranceInput').value = nsToMsInput(comparison.policy?.absolute_tolerance_ns);
    $('relativeToleranceInput').value = comparison.policy?.relative_tolerance === undefined ? '' : str(Number(comparison.policy.relative_tolerance) * 100);
    const status = comparison.state || 'inconclusive';
    const host = $('comparisonStatus'); host.className = 'comparison-status ' + statusClass(status); host.replaceChildren();
    const title = comparison.comparable === false ? 'These captures are not comparable under this policy.' : status === 'pass' ? 'The reported comparison checks passed.' : status === 'fail' ? 'The comparison reports a failed check.' : 'The available evidence is inconclusive.';
    const header = node('div', 'comparison-status-header'); header.append(stateBadge(status), node('h3', '', title)); host.append(header);
    const synthetic = [comparison.baseline_run_id, comparison.candidate_run_id].some(id => state.runs.find(run => same(run.run_id, id))?.source_kind === 'synthetic_fixture');
    host.append(node('p', '', synthetic ? 'This comparison includes synthetic evidence. The result tests the analyzer and the supplied scenario; it is not an actual QNX performance benchmark.' : 'This conclusion covers the reported policy, capture context, and functional checks. It does not establish a real-time safety guarantee.'));
    $('comparisonRunIds').textContent = str(comparison.baseline_run_id) + ' → ' + str(comparison.candidate_run_id);
    const body = $('comparisonMetricBody'); body.replaceChildren();
    for (const [key, label, isTiming] of [['latency_sample_count', 'Latency samples', false], ['median_ns', 'Median', true], ['p95_ns', 'p95', true], ['budget_misses', 'Budget misses', false], ['error_requests', 'Request errors', false], ['incomplete_requests', 'Incomplete requests', false]]) {
      const metric = comparison.metrics?.[key] || {};
      const row = node('tr');
      const change = isTiming ? formatDeltaNs(metric.delta_ns) : formatCount(metric.delta ?? metric.delta_count ?? metric.delta_ns);
      const percent = formatPercent(metric.change_percent);
      row.append(node('td', '', label), node('td', 'numeric', isTiming ? formatNs(metric.baseline) : formatCount(metric.baseline)), node('td', 'numeric', isTiming ? formatNs(metric.candidate) : formatCount(metric.candidate)), node('td', 'numeric', change + (percent ? ' (' + percent + ')' : ''))); body.append(row);
    }
    renderComparisonBars(comparison);
    const compatibility = $('compatibilityList'); compatibility.replaceChildren();
    for (const check of arr(comparison.compatibility)) {
      const item = node('div', 'compatibility-row'); const top = node('div', 'compatibility-top');
      top.append(node('span', '', human(check.field)), badge(check.match === true ? 'Match' : check.match === false ? 'Different' : 'Unknown', check.match === true ? 'pass' : 'inconclusive'));
      const values = node('div', 'compatibility-values');
      values.append(node('span', '', scalar(check.baseline)), node('span', '', scalar(check.candidate))); item.append(top, values); compatibility.append(item);
    }
    if (!arr(comparison.compatibility).length) compatibility.append(node('p', 'empty-block', 'No compatibility checks were returned.'));
    renderFunctional($('comparisonFunctional'), comparison.functional, comparison.execution);
    const findings = $('comparisonFindings'); findings.replaceChildren();
    for (const finding of arr(comparison.findings)) {
      if (typeof finding === 'string') { findings.append(node('p', 'subtle-copy', finding)); continue; }
      const item = node('div', 'small-finding'); item.append(node('strong', '', finding.title || finding.rule_id || human(finding.code || 'Finding')), node('p', '', finding.observation || finding.message || finding.description || pretty(finding))); findings.append(item);
    }
    if (!arr(comparison.findings).length) findings.append(node('p', 'subtle-copy', 'No additional comparison findings were returned.'));
    renderLimitations($('comparisonLimitations'), comparison.limitations);
    renderExportComparison();
  }
  function scalar(value) {
    if (value === null || value === undefined) return 'Not provided';
    return typeof value === 'object' ? JSON.stringify(value) : str(value);
  }
  function renderComparisonBars(comparison) {
    const host = $('comparisonBars'); host.replaceChildren();
    const metric = comparison.metrics?.median_ns;
    const baseline = parseDecimal(metric?.baseline), candidate = parseDecimal(metric?.candidate);
    if (!baseline || !candidate || baseline.numerator < 0n || candidate.numerator < 0n) { host.append(node('p', 'subtle-copy', 'A complete median comparison is not available.')); return; }
    const left = baseline.numerator * candidate.denominator, right = candidate.numerator * baseline.denominator;
    const maximum = left > right ? left : right;
    host.append(node('h4', '', 'Reported median · same visual scale'));
    for (const [label, value, numerator, className] of [['Baseline', metric.baseline, left, 'baseline'], ['Candidate', metric.candidate, right, 'candidate']]) {
      const row = node('div', 'metric-bar-row'); const track = node('div', 'metric-bar-track'); const bar = node('div', 'metric-bar ' + className);
      bar.style.width = maximum > 0n ? (Number(numerator * 10000n / maximum) / 100) + '%' : '0%'; track.append(bar);
      row.append(node('span', '', label), track, node('span', 'metric-bar-value', formatNs(value))); host.append(row);
    }
    host.append(node('p', 'metric-bar-caption', 'Visual scale uses the API measurements. Read compatibility and functional checks before interpreting a change.'));
  }
  function renderLimitations(host, limits) {
    host.replaceChildren();
    const items = Array.isArray(limits) ? limits : limits ? [limits] : [];
    if (!items.length) { host.append(node('p', 'subtle-copy', 'No additional limitations were attached. Capture provenance and the scope of the configured rules still apply.')); return; }
    const list = node('ul', 'note-list');
    for (const item of items) list.append(node('li', '', typeof item === 'string' ? item : item.message || item.description || pretty(item)));
    host.append(list);
  }
  function renderEvidenceTab() {
    const analysis = state.analysis; if (!analysis) return;
    const fields = [
      ['Run', analysis.run_id], ['Analysis', analysis.analysis_id], ['Source kind', analysis.source_kind],
      ['Clock domain', analysis.manifest.clock_domain_id], ['Target session', analysis.manifest.target_session_id],
      ['Workload', analysis.manifest.workload_id], ['Source revision', analysis.manifest.source_revision],
      ['Policy hash', analysis.policy_hash], ['Content digest', analysis.content_digest],
      ['Accepted events', analysis.quality?.accepted_events], ['Rejected events', analysis.quality?.rejected_events],
      ['Findings', arr(analysis.findings).length]
    ];
    $('identityDetails').replaceChildren(...fields.map(([name, value]) => { const row = node('div', 'identity-row'); row.append(node('dt', '', name), node('dd', '', scalar(value))); return row; }));
    renderLimitations($('evidenceLimitations'), analysis.limitations);
    $('exportReceipt').hidden = !state.lastExport;
    renderExportComparison();
  }
  function renderExportComparison() {
    const comparison = state.comparison;
    const available = comparisonIncludesAnalysis(comparison);
    $('includeComparison').disabled = !available;
    if (!available) $('includeComparison').checked = false;
    $('exportComparisonNote').textContent = available ? 'Available: ' + str(comparison.comparison_id) : 'Run a comparison involving the current capture to include it.';
  }
  function openDialog(title, content, eyebrow = 'Case detail') {
    $('dialogTitle').textContent = str(title);
    $('dialogEyebrow').textContent = eyebrow;
    $('dialogBody').replaceChildren(...(Array.isArray(content) ? content : [content]));
    if (!$('detailsDialog').open) $('detailsDialog').showModal();
    $('dialogCloseButton').focus();
  }
  function closeDialog() { $('detailsDialog').close(); }
  function jsonPreview(text, label) {
    const preview = node('pre', '', text);
    preview.tabIndex = 0;
    preview.setAttribute('role', 'region');
    preview.setAttribute('aria-label', label + ' JSON');
    return preview;
  }
  function jsonSection(title, value) {
    const host = node('section'); const toolbar = node('div', 'json-toolbar'); const text = pretty(value);
    toolbar.append(node('h3', '', title), button('Copy JSON', 'button button-small button-secondary', event => copyText(text, event.currentTarget)));
    const displayLimit = 180000;
    host.append(toolbar);
    if (text.length > displayLimit) host.append(node('p', 'subtle-copy', 'Preview limited to ' + displayLimit.toLocaleString() + ' characters. Copy JSON includes the complete object; the export preserves its full data.'));
    host.append(jsonPreview(text.length > displayLimit ? text.slice(0, displayLimit) + '\n… [preview truncated]' : text, title)); return host;
  }
  async function copyText(text, control) {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const area = node('textarea'); area.value = text; area.setAttribute('readonly', ''); area.style.position = 'fixed'; area.style.opacity = '0';
        const parent = $('detailsDialog').open ? $('detailsDialog') : document.body;
        parent.append(area); area.select();
        let copied;
        try { copied = document.execCommand('copy'); }
        finally { area.remove(); if (control.isConnected) control.focus({ preventScroll: true }); }
        if (!copied) throw new Error('Clipboard unavailable');
      }
      control.textContent = 'Copied';
      window.setTimeout(() => { if (control.isConnected) control.textContent = 'Copy JSON'; }, 1800);
    } catch (_) { showNotice('Clipboard access is unavailable. Select the visible JSON and copy it manually.', 'warning'); }
  }
  function openManifest() { if (state.analysis) openDialog('Capture manifest', [node('p', 'lead', sourceDescription(state.analysis.source_kind).note), jsonSection('Supplied capture metadata', state.analysis.manifest)], 'Provenance and collection context'); }
  function openPolicy() { if (state.analysis) openDialog('Analysis policy', [node('p', '', 'The deterministic engine evaluates this saved policy. A declared request-latency budget is not automatically a periodic-task deadline.'), jsonSection('Current policy', state.analysis.policy), node('p', 'exact-value', 'Policy hash: ' + str(state.analysis.policy_hash))], 'Exact configuration'); }
  function openQuality() {
    if (!state.analysis) return;
    const quality = state.analysis.quality || {};
    const content = node('div'); content.append(node('p', 'lead', 'Quality state: ' + human(quality.state || 'unknown')));
    const issues = arr(quality.issues);
    if (!issues.length) content.append(node('p', '', 'No input-quality issues were returned for the supported checks. This does not verify the source was recorded on a QNX target.'));
    const issueHost = node('div'); const pager = node('div', 'span-pager');
    const renderIssues = page => {
      issueHost.replaceChildren();
      for (const issue of issues.slice(page * DETAIL_PAGE_SIZE, (page + 1) * DETAIL_PAGE_SIZE)) {
        const item = node('section', 'issue'); item.append(badge(issue.code || 'Issue', 'warning'), node('h3', '', issue.message || 'Inspect this capture issue.'));
        if (issue.scope) item.append(node('p', 'mono', 'Scope: ' + scalar(issue.scope)));
        const links = node('div', 'event-links');
        for (const id of arr(issue.event_ids).slice(0, 12)) links.append(button(id + ' ↗', 'text-button', () => openRawEvent(id)));
        if (arr(issue.event_ids).length > 12) links.append(button('All ' + issue.event_ids.length + ' event references ↗', 'text-button', () => openEventList(issue.event_ids, 'Quality issue source events')));
        item.append(links); issueHost.append(item);
      }
      renderPager(pager, issues.length, DETAIL_PAGE_SIZE, page, renderIssues, 'capture issues');
    };
    renderIssues(0); content.append(node('p', 'subtle-copy', issues.length + ' available issue entr' + (issues.length === 1 ? 'y' : 'ies') + ' · ' + (quality.issue_count ?? issues.length) + ' total reported issues'), issueHost, pager, jsonSection('Quality summary', quality)); openDialog('Capture quality', content, 'Accepted, rejected, and missing evidence');
  }
  async function rawCapture(analysis) {
    const key = str(analysis.run_id) + ':' + str(analysis.content_digest);
    if (!state.rawCache.has(key)) {
      if (state.rawCache.size >= 3) state.rawCache.delete(state.rawCache.keys().next().value);
      state.rawCache.set(key, await api(runPath(analysis.run_id, '/raw')));
    }
    return state.rawCache.get(key);
  }
  function resolvePointer(root, pointer) {
    if (typeof pointer !== 'string' || !pointer.startsWith('/')) return undefined;
    let value = root;
    for (const part of pointer.slice(1).split('/').map(segment => segment.replace(/~1/g, '/').replace(/~0/g, '~'))) {
      if (value === null || typeof value !== 'object' || !Object.prototype.hasOwnProperty.call(value, part)) return undefined;
      value = value[part];
    }
    return value;
  }
  function openRawEvent(id, recordPointer = null) {
    const analysis = state.analysis; if (!analysis) return;
    const matches = eventsById(id, analysis);
    if (matches.length > 1 && recordPointer === null) {
      const content = node('div'); const entries = node('div'); const pager = node('div', 'span-pager');
      content.append(badge('AMBIGUOUS EVENT ID', 'warning'), node('p', '', matches.length + ' preserved records share this event ID. Choose an exact source pointer. The analyzer excludes ambiguous identities from authoritative aggregation.'), entries, pager);
      const renderRecords = page => {
        entries.replaceChildren();
        for (const event of matches.slice(page * DETAIL_PAGE_SIZE, (page + 1) * DETAIL_PAGE_SIZE)) {
          const item = node('section', 'issue'); item.append(button(sourceReference(event) + ' ↗', 'text-button', () => openRawEvent(id, event.source_ref?.json_pointer)), node('p', '', 'Validation: ' + human(event.validation_state || 'unknown') + ' · ' + human(event.event_type))); entries.append(item);
        }
        renderPager(pager, matches.length, DETAIL_PAGE_SIZE, page, renderRecords, 'source records');
      };
      renderRecords(0); openDialog('Ambiguous event ' + str(id), content, 'Multiple original source records'); return;
    }
    const normalized = recordPointer === null ? matches[0] || null : matches.find(event => event.source_ref?.json_pointer === recordPointer) || null;
    const content = node('div'); const pending = node('p', 'subtle-copy', 'Loading the preserved source record…'); content.append(pending);
    openDialog('Event ' + str(id), content, 'Original evidence and normalized view');
    const dialogSequence = $('dialogTitle').textContent;
    task('Reading source event…', async () => {
      let raw;
      try { raw = await rawCapture(analysis); }
      catch (error) { pending.textContent = 'The original source record could not be retrieved. Close this detail and retry after the local service is available.'; throw error; }
      let original = resolvePointer(raw, normalized?.source_ref?.json_pointer);
      if (original === undefined && normalized?.source_ref?.record_index !== undefined) original = arr(raw.events)[Number(normalized.source_ref.record_index)];
      if (original === undefined && matches.length <= 1) original = arr(raw.events).find(event => event && same(event.event_id, id));
      if (!content.isConnected || $('dialogTitle').textContent !== dialogSequence) return;
      content.replaceChildren();
      const source = node('div', 'source-box'); source.append(node('div', 'mono', 'Reference: ' + sourceReference(normalized)), node('div', 'mono', 'Record hash: ' + (normalized?.source_ref?.record_sha256 || normalized?.source_ref?.raw_sha256 || 'not provided'))); content.append(source);
      if (original !== undefined) content.append(jsonSection('Original captured record', original));
      else content.append(node('p', '', 'The original record could not be located with the supplied references. Do not treat an unavailable source as verified.'));
      if (normalized) content.append(jsonSection('Normalized analyzer view', normalized));
      else content.append(node('p', '', 'This event was not present in the accepted normalized records. It may have been rejected during validation.'));
    });
  }
  function openEventList(ids, title) {
    const list = node('div'); const items = node('div'); const pager = node('div', 'span-pager');
    list.append(node('p', 'subtle-copy', arr(ids).length + ' referenced event' + (arr(ids).length === 1 ? '' : 's')), items, pager);
    const renderEvents = page => {
      items.replaceChildren();
      for (const id of arr(ids).slice(page * DETAIL_PAGE_SIZE, (page + 1) * DETAIL_PAGE_SIZE)) {
        const event = eventById(id); const item = node('section', 'issue');
        item.append(button(id + ' ↗', 'text-button', () => openRawEvent(id)), node('p', 'mono', eventReferenceById(id)), node('p', '', event ? human(event.event_type) + ' · ' + (event.process_name || event.producer_id || 'Participant not provided') : eventsById(id).length > 1 ? 'Ambiguous identity: select an exact original record.' : 'Not present among accepted normalized events.')); items.append(item);
      }
      if (!arr(ids).length) items.append(node('p', '', 'No event references were attached.'));
      renderPager(pager, arr(ids).length, DETAIL_PAGE_SIZE, page, renderEvents, 'event references');
    };
    renderEvents(0); openDialog(title, list, 'Evidence index');
  }
  function openExamples() {
    const host = node('div'); host.append(node('p', '', 'Bundled examples are synthetic fixtures. Their generated findings exercise the real local analyzer; they are not measurements from a QNX target.'));
    const grid = node('div', 'example-grid');
    for (const example of state.examples) {
      const card = node('article', 'example-card'); card.append(badge('SYNTHETIC FIXTURE', 'synthetic'), node('h3', '', example.title || human(example.id)), node('p', '', example.description || 'Open this fixture in the local analyzer.'), node('div', 'mono', example.id));
      card.append(button('Open example →', 'button button-secondary', event => task('Opening example capture…', async () => {
        const result = await api('/api/v1/examples/' + encodeURIComponent(example.id) + '/open', { method: 'POST', json: {} });
        await refreshRuns(); await loadRun(result.run_id); closeDialog(); showTab('Investigate'); showNotice('Opened a synthetic example. Its provenance remains visible throughout the case.');
      }, event.currentTarget)));
      grid.append(card);
    }
    if (!state.examples.length) grid.append(node('p', '', 'The server has not returned an example catalog. Refresh the page or import your own capture.'));
    host.append(grid); openDialog('Choose a case to explore', host, 'Labeled examples · real analyzer');
  }
  async function importFile(file) {
    if (!file) return;
    const maxBytes = Number(state.health?.limits?.max_import_bytes) || 50 * 1024 * 1024;
    if (file.size > maxBytes) throw new Error('This capture is ' + formatBytes(file.size) + '. The local import limit is ' + formatBytes(maxBytes) + '. Narrow the capture or package a supported smaller case.');
    const lower = file.name.toLowerCase();
    if (!lower.endsWith('.json') && !lower.endsWith('.zip')) throw new Error('Choose a capture .json file or a previously exported .zip case.');
    const mime = lower.endsWith('.zip') ? 'application/zip' : 'application/json';
    const result = await api('/api/v1/imports', { method: 'POST', headers: { 'Content-Type': mime }, body: file });
    if (!result.run_id) throw new Error('The import returned no run identifier. Refresh local runs before retrying.');
    await refreshRuns(); await loadRun(result.run_id);
    if (result.comparison_id) {
      state.comparison = await api('/api/v1/comparisons/' + encodeURIComponent(result.comparison_id));
      renderComparison(); renderExportComparison();
    }
    showTab('Investigate');
    showNotice('Imported ' + file.name + '. Review the capture quality and source provenance before interpreting its findings.');
  }
  async function applyBudget() {
    if (!state.analysis) return;
    let budget;
    try { budget = msToNs($('budgetInput').value, 'Request budget'); $('budgetInput').removeAttribute('aria-invalid'); }
    catch (error) { $('budgetInput').setAttribute('aria-invalid', 'true'); $('budgetInput').focus(); throw error; }
    const id = state.analysis.run_id;
    const sequence = ++state.loadSequence;
    const policy = { ...state.analysis.policy, budget_ns: budget };
    invalidateComparison('Compare the runs again after checking the saved request policy.');
    const result = await api(runPath(id, '/analyses'), { method: 'POST', json: policy });
    if (sequence !== state.loadSequence || !same(state.analysis?.run_id, id)) { await refreshRuns(); showNotice('Recomputed the saved policy for ' + str(id) + '. The active capture selection was preserved.'); return; }
    setAnalysis(result, true); await refreshRuns(); renderComparison();
    showNotice('Recomputed the analysis with the saved budget. Run any comparison again so it uses the updated policy.');
  }
  async function compareRuns() {
    const baseline = $('baselineSelect').value, candidate = $('candidateSelect').value;
    if (!baseline || !candidate) throw new Error('Open or import two captures before comparing them.');
    if (baseline === candidate) throw new Error('Choose different baseline and candidate captures.');
    const readTolerance = (id, parse) => {
      const field = $(id);
      try { const value = parse(field.value.trim()); field.removeAttribute('aria-invalid'); return value; }
      catch (error) { field.setAttribute('aria-invalid', 'true'); field.closest('details').open = true; field.focus(); throw error; }
    };
    const absolute = readTolerance('absoluteToleranceInput', text => msToNs(text, 'Absolute tolerance', true));
    const relative = readTolerance('relativeToleranceInput', text => {
      if (!/^\d+(?:\.\d+)?$/.test(text)) throw new Error('Relative tolerance must be a nonnegative percentage.');
      const value = Number(text) / 100;
      if (!Number.isFinite(value)) throw new Error('Relative tolerance is outside the supported numeric range.');
      return value;
    });
    hideNotice();
    invalidateComparison('Comparing the selected captures and policy…');
    const sequence = state.comparisonSequence, loadSequence = state.loadSequence;
    let comparison;
    try {
      comparison = await api('/api/v1/comparisons', { method: 'POST', json: { baseline_run_id: baseline, candidate_run_id: candidate, policy: { comparison_metric: 'median_ns', absolute_tolerance_ns: absolute, relative_tolerance: relative } } });
    } catch (error) {
      if (sequence === state.comparisonSequence) $('comparisonEmpty').querySelector('p').textContent = 'The comparison did not complete. Review the error, then compare the selected captures again.';
      throw error;
    }
    if (sequence !== state.comparisonSequence || loadSequence !== state.loadSequence) {
      showNotice('The active analysis or comparison inputs changed while the comparison ran. Compare evidence again with the current selections.', 'warning');
      return;
    }
    state.comparison = comparison;
    renderComparison();
    if (comparisonIncludesAnalysis(comparison)) $('includeComparison').checked = true;
    $('comparisonStatus').scrollIntoView({ block: 'nearest', behavior: 'auto' });
  }
  function safeFilename(value) { return str(value).replace(/[^a-zA-Z0-9._-]/g, '_').slice(0, 100) || 'capture'; }
  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob); const anchor = node('a'); anchor.href = url; anchor.download = filename; document.body.append(anchor); anchor.click(); anchor.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  async function downloadRaw() {
    const analysis = state.analysis; if (!analysis) return;
    const response = await api(runPath(analysis.run_id, '/raw'), { binary: true });
    downloadBlob(await response.blob(), 'casebook-' + safeFilename(analysis.run_id) + '-capture.json');
    showNotice('Downloaded the preserved original capture bytes for ' + str(analysis.run_id) + '.');
  }
  async function downloadReport() {
    const analysis = state.analysis; if (!analysis) return;
    const response = await api(runPath(analysis.run_id, '/report'), { binary: true });
    downloadBlob(await response.blob(), 'casebook-' + safeFilename(analysis.run_id) + '-report.html');
    showNotice('Downloaded the generated HTML report for ' + str(analysis.run_id) + '.');
  }
  async function exportCase() {
    const analysis = state.analysis; if (!analysis) return;
    const payload = { run_id: analysis.run_id };
    if ($('includeComparison').checked && !$('includeComparison').disabled) payload.comparison_id = state.comparison.comparison_id;
    const result = await api('/api/v1/exports', { method: 'POST', json: payload });
    if (!result.download_url || !result.export_id) throw new Error('The server did not return a complete export receipt.');
    const response = await api(result.download_url, { binary: true });
    const blob = await response.blob();
    downloadBlob(blob, 'casebook-' + safeFilename(analysis.run_id) + '.zip');
    if (!same(state.analysis?.run_id, analysis.run_id) || !same(state.analysis?.analysis_id, analysis.analysis_id)) { showNotice('Created and downloaded the case ZIP for ' + str(analysis.run_id) + '. The active analysis was not changed.'); return; }
    state.lastExport = result;
    const receipt = $('exportReceipt'); receipt.replaceChildren(node('p', '', 'Case bundle generated and download started.'), node('p', '', 'Size: ' + formatBytes(result.bytes ?? blob.size)), node('p', 'mono', 'SHA-256: ' + str(result.sha256 || 'not returned')), node('p', 'mono', 'Export: ' + str(result.export_id))); receipt.hidden = false;
    showNotice('Created the case ZIP. The receipt below identifies the generated bundle.');
  }
  async function explainRun() {
    if (!state.analysis) return;
    const analysis = state.analysis;
    const result = await api(runPath(analysis.run_id, '/explain'), { method: 'POST', json: {} });
    if (!same(state.analysis?.analysis_id, analysis.analysis_id)) throw new Error('The active analysis changed while the guide was generated. Generate the guide again for the current case.');
    const content = node('div'); content.append(badge('RULE-BASED · NO EXTERNAL LLM', 'observed'));
    if (result.summary) content.append(node('p', 'lead', typeof result.summary === 'string' ? result.summary : pretty(result.summary)));
    const steps = arr(result.steps);
    if (steps.length) { const list = node('ol'); for (const step of steps) list.append(node('li', '', typeof step === 'string' ? step : step.text || step.message || pretty(step))); content.append(list); }
    for (const finding of arr(result.findings)) {
      const item = node('section', 'issue');
      if (typeof finding === 'string') item.append(node('p', '', finding));
      else {
        item.append(badge(finding.rule_id || 'Rule', statusClass(finding.state)), node('h3', '', finding.title || 'Evidence-guided check'), node('p', '', finding.observation || finding.explanation || finding.message || pretty(finding)));
        if (finding.hypothesis) item.append(node('p', '', 'Hypothesis: ' + finding.hypothesis));
        if (finding.next_check) item.append(node('p', '', 'Next check: ' + finding.next_check));
        if (arr(finding.event_ids).length) item.append(button('Inspect supporting records ↗', 'text-button', () => openEventList(finding.event_ids, finding.title || 'Source records')));
      }
      content.append(item);
    }
    const limitations = node('div'); renderLimitations(limitations, result.limitations); content.append(limitations);
    if (!result.summary && !steps.length && !arr(result.findings).length) content.append(jsonSection('Returned deterministic guide', result));
    openDialog(result.title || 'Evidence-guided investigation', content, 'Deterministic explanation');
  }
  function openHelp() {
    const content = node('div'); content.append(node('p', 'lead', 'IPC Casebook analyzes a documented application capture, relates findings to source records, and compares results without hiding missing evidence.'));
    const grid = node('div', 'help-grid');
    for (const [title, text] of [
      ['1. Establish the source', 'Import a capture JSON or a previously exported ZIP. Check the manifest, target session, workload, and source revision. Bundled examples are always labeled synthetic.'],
      ['2. Inspect one request', 'Select a request or finding. The timeline shows elapsed application spans; the evidence note links to original records and separates observations from hypotheses.'],
      ['3. Recompute deliberately', 'Change the declared request budget to create a new analysis revision. Keep workload and functional requirements visible when comparing a candidate.'],
      ['4. Preserve the case', 'Export a JSON capture, readable HTML report, or case ZIP. The same input and policy should reproduce the deterministic findings.']
    ]) { const section = node('section'); section.append(node('h3', '', title), node('p', '', text)); grid.append(section); }
    content.append(grid, node('h3', '', 'Evidence vocabulary'));
    const meanings = node('ul');
    for (const text of ['Observed: directly supported by accepted capture records and deterministic calculations.', 'Hypothesis: a possible explanation that still needs a specific engineering check.', 'Inconclusive: required records, functional checks, or comparison context are absent or inconsistent.', 'A passed synthetic analysis validates that supplied scenario, not an actual QNX runtime or real-time safety.']) meanings.append(node('li', '', text));
    content.append(meanings, node('h3', '', 'Keyboard navigation'), node('p', '', 'Use Left and Right Arrow, Home, or End on the work-area tabs. Select spans with Enter or Space, or open the equivalent span table. Tables and JSON previews can receive keyboard focus for scrolling. Escape closes a detail dialog. Pagination keeps focus on an available page control.'));
    content.append(node('h3', '', 'Bring evidence from QNX'), node('p', '', 'Follow docs/QNX_SETUP.md in the project folder to build and run the native sample in your authorized QNX environment. Package the collected files with scripts/package_capture.py, then import that JSON here. Check the declared target, source revision, capture quality, and required work before comparing it. Host examples do not require the QNX SDK.'));
    content.append(node('h3', '', 'Input and environment'), node('p', '', 'The supported capture envelope contains manifest, events, responses, telemetry, and policy fields. Collection instructions and the capture contract are included in the project docs folder. The host analyzer does not execute imported commands or upload captures to an external AI provider.'));
    if (state.health) content.append(jsonSection('Current host status', state.health));
    openDialog('The casebook field guide', content, 'A complete, inspectable workflow');
  }
  function renderHealth() {
    const health = state.health || {};
    $('connectionStatus').className = 'connection-status online';
    $('connectionStatus').replaceChildren(node('span', 'status-dot'), node('span', '', 'Local analyzer connected'));
    const native = health.native || {};
    const parts = [health.version ? 'Host ' + health.version : 'Host analyzer'];
    parts.push(native.qcc_available ? 'QNX compiler detected' : 'QNX compiler not detected');
    parts.push(native.target_verified ? 'Target verification reported by host' : 'QNX runtime not verified');
    $('footerEnvironment').textContent = parts.join(' · ');
  }
  function wireEvents() {
    $('dismissNotice').addEventListener('click', hideNotice);
    $('helpButton').addEventListener('click', openHelp);
    $('dialogCloseButton').addEventListener('click', closeDialog);
    $('detailsDialog').addEventListener('click', event => { if (event.target === $('detailsDialog')) { const bounds = $('detailsDialog').getBoundingClientRect(); if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) closeDialog(); } });
    for (const id of ['examplesButton', 'emptyExamplesButton', 'comparisonExamplesButton']) $(id).addEventListener('click', openExamples);
    for (const id of ['importButton', 'emptyImportButton']) $(id).addEventListener('click', () => $('captureInput').click());
    $('captureInput').addEventListener('change', event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) task('Importing and analyzing capture…', () => importFile(file), $('importButton')); });
    $('runSelect').addEventListener('change', event => task('Opening capture analysis…', () => loadRun(event.target.value), $('runSelect')));
    $('refreshRunsButton').addEventListener('click', event => task('Refreshing local captures…', async () => { await refreshRuns(); if (state.analysis) await loadRun(state.analysis.run_id, true); else if (state.runs.length) await loadRun(state.runs[0].run_id); showNotice('Local run history refreshed.'); }, event.currentTarget));
    const names = ['Investigate', 'Compare', 'Evidence'];
    names.forEach((name, index) => {
      $('tab' + name).addEventListener('click', () => showTab(name));
      $('tab' + name).addEventListener('keydown', event => {
        let next;
        if (event.key === 'ArrowRight') next = (index + 1) % names.length;
        if (event.key === 'ArrowLeft') next = (index + names.length - 1) % names.length;
        if (event.key === 'Home') next = 0; if (event.key === 'End') next = names.length - 1;
        if (next !== undefined) { event.preventDefault(); showTab(names[next], true); }
      });
    });
    document.querySelectorAll('[data-go-tab]').forEach(control => control.addEventListener('click', () => { showTab(control.dataset.goTab, true); document.querySelector('.tabs').scrollIntoView({ block: 'start', behavior: 'auto' }); }));
    for (const id of ['manifestButton', 'evidenceManifestButton']) $(id).addEventListener('click', openManifest);
    $('viewFindingEvidence').addEventListener('click', () => $('evidenceRailTitle').focus());
    $('policyDetailsButton').addEventListener('click', openPolicy); $('qualityButton').addEventListener('click', openQuality);
    $('budgetForm').addEventListener('submit', event => { event.preventDefault(); task('Recomputing policy findings…', applyBudget, $('budgetApplyButton')); });
    $('requestSearch').addEventListener('input', () => { state.requestPage = 0; renderRequestTable(); });
    $('requestFilter').addEventListener('change', () => { state.requestPage = 0; renderRequestTable(); });
    $('allFindingsToggle').addEventListener('change', () => { state.findingPage = 0; renderFindings(); });
    for (const id of ['baselineSelect', 'candidateSelect', 'absoluteToleranceInput', 'relativeToleranceInput']) {
      $(id).addEventListener(id.endsWith('Select') ? 'change' : 'input', event => {
        event.currentTarget.removeAttribute('aria-invalid');
        invalidateComparison('The comparison inputs changed. Run Compare evidence to evaluate the current selections and policy.');
      });
    }
    $('compareForm').addEventListener('submit', event => { event.preventDefault(); task('Comparing evidence and functional checks…', compareRuns, $('compareButton')); });
    $('rawDownloadButton').addEventListener('click', event => task('Preparing the original capture…', downloadRaw, event.currentTarget));
    $('reportDownloadButton').addEventListener('click', event => task('Generating the run report…', downloadReport, event.currentTarget));
    $('exportButton').addEventListener('click', event => task('Creating the evidence package…', exportCase, event.currentTarget));
    $('explainButton').addEventListener('click', event => task('Generating the deterministic guide…', explainRun, event.currentTarget));
    window.addEventListener('hashchange', () => {
      const params = new URLSearchParams(location.hash.slice(1)); const id = params.get('run');
      const view = human(params.get('view') || 'Investigate'); if (['Investigate', 'Compare', 'Evidence'].includes(view)) showTab(view);
      if (id && !same(id, state.analysis?.run_id)) task('Opening linked capture…', () => loadRun(id));
    });
  }
  async function initialize() {
    wireEvents();
    if (!['http:', 'https:'].includes(location.protocol)) {
      $('emptyState').hidden = false;
      showNotice('Open IPC Casebook through its local server, not as a file. Follow the README and open the loopback address the server prints.', 'error'); return;
    }
    await task('Connecting to the local casebook…', async () => {
      await session();
      const [health, catalog, runs] = await Promise.all([api('/api/v1/health'), api('/api/v1/examples'), api('/api/v1/runs')]);
      state.health = health; state.examples = arr(catalog.examples); state.runs = arr(runs.runs); renderHealth(); renderRunOptions();
      const params = new URLSearchParams(location.hash.slice(1)); const requestedRun = params.get('run');
      const requestedView = human(params.get('view') || 'Investigate');
      if (['Investigate', 'Compare', 'Evidence'].includes(requestedView)) state.tab = requestedView;
      const id = state.runs.some(run => same(run.run_id, requestedRun)) ? requestedRun : state.runs[0]?.run_id;
      if (id) await loadRun(id); else { $('emptyState').hidden = false; $('workspace').hidden = true; }
    });
    if (!state.analysis) { $('emptyState').hidden = false; $('workspace').hidden = true; }
    if (!state.health) {
      $('connectionStatus').className = 'connection-status error';
      $('connectionStatus').replaceChildren(node('span', 'status-dot'), node('span', '', 'Local connection unavailable'));
      $('emptyState').hidden = false;
      $('emptyTitle').textContent = 'Connect to the local analyzer.';
      $('pageDescription').textContent = 'Start the local server using the README, then open the loopback address it prints. Refresh this page when the server is ready.';
    }
  }
  document.addEventListener('DOMContentLoaded', initialize);
})();
