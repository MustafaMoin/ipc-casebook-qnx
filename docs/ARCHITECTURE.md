# Architecture and engineering decisions

## Local application boundaries

The capture producer and the host analysis engine have different responsibilities. Native source observes explicit application IPC call sites; the engine validates and interprets that versioned contract. The browser displays engine-owned metrics and links back to preserved records.

```mermaid
flowchart TD
  A["Native application instrumentation"] --> C["Capture packager"]
  B["Labeled synthetic fixtures"] --> D["Immutable original capture"]
  C --> D
  D --> E["Deterministic analysis engine"]
  E --> F["Versioned analysis and comparison"]
  F --> G["Local browser workbench"]
  D --> H["Portable evidence ZIP"]
  F --> H
  H --> E
```

The host runtime uses Python's standard library. Plain HTML/CSS/JavaScript removes package installation and build-chain requirements for judges. This differs from the earlier roadmap's possible FastAPI/React stack; the selected implementation keeps one authoritative engine and one local executable entry point.

## Modules

| Module | Responsibility |
| --- | --- |
| `engine.py` | Validation, exact nanosecond arithmetic, span correlation, R001–R004, functional evidence and deterministic output. No I/O. |
| `examples.py` | Fresh copies of six explicitly synthetic captures. |
| `storage.py` | Original bytes, analysis revisions, digest validation, atomic file replacement and guarded ZIP replay. |
| `reports.py` | Escaped offline HTML and deterministic evidence guidance. |
| `server.py` | Loopback-only HTTP routes, session token, Origin/Host checks and bounded requests. |
| `cli.py` | Same engine and store through command-line operations. |
| `static/app.js` | Selection, forms, timeline layout, pagination, safe text rendering and downloads. |
| `qnx-sample/` | Native message-passing experiment, bounded queue and buffered event records. |

## Time and correlation

Raw timestamps are decimal strings representing unsigned 64-bit nanoseconds. Authoritative calculations use Python integers and fractions. The browser uses relative values for chart layout and retains exact values in evidence views. It never determines a pass/fail metric independently.

Events share a run/session/clock scope before intervals can be subtracted. Correlation uses explicit request, span and producer identities. A PID, thread ID, connection ID or receive ID is context, not a globally unique request key. The same producer cannot change process/thread identity during a capture.

Synchronous parent/child relationships describe nesting. Asynchronous work uses `linked_request_id` and `work_item_id`; it may complete after the main reply and is not falsely represented as a nested synchronous child. A server's post-`MsgReply` log may follow the client's `MsgSend` return on a different CPU; the engine does not require that unsupported total ordering.

R002 takes the union of valid child intervals, clipped when necessary with an explicit quality issue. It never sums overlapping children as independent time. Immediate-parent containment and lineage cycles are checked separately.

## State model

`pass`, `fail`, `inconclusive` and `not_applicable` carry different meanings. Missing evidence is not a success and is not fabricated into a failure measurement. A known independent violation can remain visible even when another part of the capture is incomplete. Overall summaries include quality, functional evidence and explicitly reported runtime errors.

Response verification compares expected and actual JSON values with type distinctions. Telemetry verification reconciles item identities across expected, accepted, completed, failed and rejected sets. Duplicate completion, outstanding work, inconsistent terminal states, record/ledger contradictions and incomplete draining prevent success. Optional sink records check payload values and delivery multiplicity; absent payload evidence is disclosed rather than invented.

Comparisons require equivalent declared workload, target profile, response contract, instrumentation, policy and valid evidence. Per-run durations can be compared across separate boots; absolute timestamps are never subtracted across those boots. The allowed metric regression is `max(absolute tolerance, baseline × relative tolerance)`. Candidate budget breaches and functional errors still fail independently.

## Evidence lifecycle

Original imported JSON bytes are written once. A repeated run ID is accepted only for the same canonical capture. Exact stored-byte hashes are checked when originals are read. Policy changes generate distinct analysis revisions; they do not rewrite the capture. Comparison bundles pin both analysis revisions even if a later policy change updates the currently selected view.

ZIP bundles contain raw captures, their policies, derived analyses, reports and a member digest manifest. Replay validates paths, compression, sizes and checksums, then recomputes analysis. Stored derived results are never accepted as the source of truth. A modified bundle with newly recomputed checksums is still only self-described evidence; hashes are not signatures.

Writes use a temporary file, flush and atomic replacement. Bundle import validates all captures and its comparison policy before creating or updating cases. A local disk failure can still interrupt a multi-file operation; original files remain individually verifiable. There is no distributed transaction or multi-user database in this release.

Concurrent CLI/server mutations on a local case directory share an operating-system file lock as well as a reentrant thread lock. Comparisons select their revisions under that lock; reanalysis returns its own saved revision. Acquisition has a 30-second timeout with a controlled busy error. Unique temporary files prevent temporary-name collisions. Multi-process tests preserve all twelve concurrent revisions and exercise timeout and process-exit lock release. Network filesystems and distributed transactions are unsupported; construct a new store instance in each worker process. See `AUTOMATION.md` for operational details and primary locking references.

## Local security boundary

The server binds only to `127.0.0.1`. Only the current loopback Host/port is accepted. Browser requests with another Origin are rejected, and API calls use a random in-memory session token obtained through the same-origin session endpoint. Tokens are not stored in browser localStorage or accepted from query parameters. There is no wildcard CORS configuration.

Imports do not execute code, select host paths or invoke a shell. ZIPs are inspected in memory; paths are never extracted. Directory traversal, absolute paths, duplicate members, symlinks, special files, encrypted members, unsupported compression and excessive expansion are rejected. UI text uses DOM text insertion and reports HTML-escape imported data.

The application assumes the local operating-system user is trusted. It is not designed to resist an administrator controlling the data directory or browser. Case data is not encrypted at rest. Deploying this server on a public interface is outside its design; the supplied launcher does not expose such an option.

## Changes from the planning pack

The first native experiment uses one process with role threads and private channels, rather than three independently supervised processes. This keeps the native IPC experiment auditable but does not establish process isolation. The host implementation uses the standard library and browser APIs instead of a framework build chain. The optional external-AI layer is replaced by a fully implemented deterministic evidence guide. These are explicit release decisions, not claims that every roadmap extension was implemented.
