# Supported data and API contract

## Capture envelope

The import format is UTF-8 JSON with top-level `manifest`, `events`, `responses`, `telemetry` and optional `policy`. Start from `python -m ipc_casebook examples baseline --out baseline.json` for a complete valid fixture. Do not relabel it as a native capture.

The manifest schema is `casebook.manifest.v1`. Required metadata includes `run_id`, `label`, `source_kind`, `target_session_id`, `clock_domain_id`, `target` (`os`, `version`, `architecture`, `profile`), `workload_id`, `response_contract`, `instrumentation_version`, `expected_producers`, `source_revision` and `provenance_note`.

Supported source kinds are `synthetic_fixture`, `qnx_app_capture` and `external_qnx_recording`. Source kinds describe operator-supplied evidence; they do not authenticate its origin. Contradictory synthetic fixture markers cannot be upgraded simply by changing one label.

Each event uses schema `casebook.capture.v1`. It has a unique `event_id`, run/session/clock scope, `producer_id`, a contiguous per-producer integer `sequence`, `process_instance_id`, nonnegative integer `pid`/`tid`, `process_name`, decimal-string `ts_ns`, `event_type`, correlation fields, operation and status. Timestamps must fit unsigned 64-bit range. `status` is `ok`, `error`, `timeout` or null; send-return events require an explicit outcome.

Correlation fields are `request_id`, `span_id`, `parent_span_id`, `linked_request_id` and `work_item_id`. Optional context such as `code_location`, `qnx_context` and `result` is retained. Attributes are bounded scalar fields. Unknown or invalid records remain evidence-quality issues, not invented completions.

Supported event types:

- `run.start`, `run.end`
- `ipc.send.enter`, `ipc.send.return`, `ipc.receive.return`
- `ipc.reply.enter`, `ipc.reply.return`
- `telemetry.enqueue`, `telemetry.dequeue`, `telemetry.complete`, `telemetry.failed`, `telemetry.rejected`
- `capture.summary`

Each expected producer supplies one summary with `dropped_events` and `flush_complete`. If `recorded_events` is present, it counts that producer's records **excluding the summary itself**. Missing boundaries, sequence gaps, count disagreement, loss and incomplete flushes are visible limitations.

Responses are `{request_id, expected, actual, status}` objects. Native response objects use `value` and `telemetry_accepted`; known send-return scalar results are compared with `actual.value`. Telemetry requires `expected_ids`, `accepted_ids`, `completed_ids`, `failed_ids`, `rejected_ids`, `drain_complete`, `queue_capacity` and `overflow_policy`. Optional `sink_records` contain `work_item_id`, `expected_value`, `actual_value` and `deliveries`.

The engine adds an authoritative `source_ref` to each normalized event, including its JSON pointer and raw-record digest. The original input, including any original source fields, remains unchanged in the capture file.

## Default policy

```json
{
  "operation": "control.request",
  "budget_ns": "10000000",
  "nested_min_ns": "1000000",
  "nested_share_threshold": 0.5,
  "warmup_count": 0,
  "comparison_metric": "median_ns",
  "absolute_tolerance_ns": "1000000",
  "relative_tolerance": 0.1
}
```

Overrides merge with capture policy/defaults and are validated. Unknown keys are rejected. Exact time values stay strings. A comparison cannot override previously analyzed budgets or warmup settings to hide incompatible analyses; reanalyze both captures consistently first.

Median uses complete successful selected root requests after declared warmup exclusions. Even-sized medians preserve half nanoseconds. Errors/incomplete attempts remain visible in totals. p95 uses nearest rank and is null below 100 successful measured samples. Zero duration is a value; missing duration is null.

## HTTP routes

Start the server and obtain a random token from `GET /api/v1/session`. Every other API route requires `X-Casebook-Token`. The browser handles this automatically; the CLI does not require HTTP.

| Method and route | Purpose |
| --- | --- |
| `GET /api/v1/health` | Version, local mode, limits and separate native-verification status. |
| `GET /api/v1/examples` | Synthetic example catalog. |
| `POST /api/v1/examples/{id}/open` | Import one example; send an empty JSON object. |
| `GET /api/v1/runs` | Local case summaries. |
| `GET /api/v1/runs/{id}` | Current complete analysis. |
| `POST /api/v1/imports` | Import JSON (`application/json`) or exported ZIP (`application/zip`). |
| `POST /api/v1/runs/{id}/analyses` | Create/select analysis revision from policy object. |
| `GET /api/v1/runs/{id}/raw` | Exact original JSON bytes. |
| `GET /api/v1/runs/{id}/events?cursor=0&limit=100` | Normalized records with source references; limit 1–1000. |
| `POST /api/v1/comparisons` | Body: `baseline_run_id`, `candidate_run_id`, optional policy. |
| `GET /api/v1/comparisons/{id}` | Saved comparison with pinned analysis IDs. |
| `POST /api/v1/exports` | Body: `run_id`, optional `comparison_id`; returns download URL/digest/size. |
| `GET /api/v1/exports/{id}/download` | Portable ZIP bytes. |
| `GET /api/v1/runs/{id}/report` | Escaped standalone HTML report. |
| `POST /api/v1/runs/{id}/explain` | Deterministic evidence guide. |

Percent-encode each identifier as one URL segment. Dot-only run IDs `.` and `..` are rejected because browsers normalize them. API errors have shape `{"error":{"code":"...","message":"..."}}` and use meaningful HTTP status codes. Reports/downloads use authenticated fetch; query-string tokens are not accepted.

## Boundaries

JSON input is limited to 128 nesting levels; invalid Unicode scalar text, duplicate properties and non-finite/overflowing numbers are rejected with controlled errors. Requests are limited to 50 MiB and captures to 100,000 events, 256 expected producers and 128 levels of synchronous span lineage. At most 500 individual quality issues are listed, with an explicit additional-issue count when necessary. Native JSONL packaging also limits individual records to 64 KiB and explicitly selected event files to 16. ZIP replay limits members to 64, expanded bytes to 100 MiB and an individual member to 50 MiB. Only stored/deflated members are accepted; extreme expansion ratios are rejected. Derived local analyses and comparisons are capped at 100 MiB. Stored derived records allow eight additional nesting levels for wrappers around a valid input payload; raw captures and policies retain the 128-container limit.

These are upper bounds, not a promise that every maximum-size capture can be exported with a second equally large capture and a report. If a full bundle exceeds limits, split the source workload into smaller complete capture runs. Do not truncate records and present the result as complete.

## Bundle schema

`bundle.json` has schema `casebook.bundle.v1`, `primary_run_id`, capture descriptors, optional comparison pairing/policy and SHA-256 digests for all other members. Capture descriptors point to `capture.json`, `policy.json` and `analysis.json`. HTML reports and a replay README are included.

Every declared member must exist and every actual member must be declared. Replay verifies digests and recomputes analyses and comparison. It ignores saved derived conclusions as evidence inputs. Analysis IDs depend on engine version, capture and policy; content digests cover deterministic outputs. This release uses `casebook.engine.v2` because rule behavior changed. Replaying an older bundle recomputes its conclusions under this engine and can produce different analysis IDs or verdicts. Retain the original bundle for history and inspect the new analysis; comparisons require compatible engine versions. Increment the engine version when releasing changed rule behavior.
