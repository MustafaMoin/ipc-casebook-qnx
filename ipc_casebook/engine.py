"""Deterministic, offline analysis of explicitly instrumented IPC captures.

This module measures application-observed intervals. It does not infer kernel
states, certify deadlines, or authenticate an operator's QNX provenance claim.
All authoritative timestamp arithmetic uses integers/Fraction, never floats.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from fractions import Fraction
import hashlib
import json
import math
import re
from typing import Any


ENGINE_VERSION = "casebook.engine.v2"
MAX_EVENTS = 100_000
MAX_ISSUES = 500
MAX_PRODUCERS = 256
MAX_SPAN_DEPTH = 128
MAX_JSON_DEPTH = 128
MAX_UINT64 = (1 << 64) - 1
EVENT_TYPES = frozenset({
    "run.start", "run.end", "ipc.send.enter", "ipc.send.return",
    "ipc.receive.return", "ipc.reply.enter", "ipc.reply.return",
    "telemetry.enqueue", "telemetry.dequeue", "telemetry.complete",
    "telemetry.failed", "telemetry.rejected", "capture.summary",
})
SOURCE_KINDS = frozenset({
    "synthetic_fixture", "qnx_app_capture", "external_qnx_recording",
})
DEFAULT_POLICY = {
    "operation": "control.request",
    "budget_ns": "10000000",
    "nested_min_ns": "1000000",
    "nested_share_threshold": 0.5,
    "warmup_count": 0,
    "comparison_metric": "median_ns",
    "absolute_tolerance_ns": "1000000",
    "relative_tolerance": 0.1,
}
LIMITATIONS = [
    "Intervals are observed application-call elapsed time, not pure CPU time or exact kernel SEND/REPLY wait states.",
    "A nested interval suggests a path to investigate; it does not prove deadlock, priority inversion, or a universal root cause.",
    "Capture origin and target verification are operator assertions; hashes establish integrity, not authenticity.",
    "Synthetic fixtures validate host behavior and do not establish a QNX build, target execution, or measured production performance.",
    "Finite captures and emulator runs do not establish worst-case real-time bounds.",
]


class CaptureError(ValueError):
    """The input or policy cannot be interpreted safely as a capture."""


def _validate_json(value: Any, *, max_depth: int = MAX_JSON_DEPTH) -> None:
    """Bound nesting before deepcopy/encoding and reject non-JSON Python values."""
    active: set[int] = set()
    stack = [(None, iter((value,)))]
    while stack:
        marker, values = stack[-1]
        try:
            current = next(values)
        except StopIteration:
            stack.pop()
            if marker is not None:
                active.remove(marker)
            continue
        if isinstance(current, (dict, list)):
            marker = id(current)
            if marker in active:
                raise CaptureError("Capture must contain finite, acyclic JSON values.")
            if len(stack) > max_depth:
                raise CaptureError(f"JSON exceeds the supported nesting depth of {max_depth} container levels.")
            if isinstance(current, dict):
                if any(not isinstance(key, str) for key in current):
                    raise CaptureError("JSON object keys must be strings.")
                children = (part for pair in current.items() for part in pair)
            else:
                children = iter(current)
            active.add(marker)
            stack.append((marker, children))
        elif isinstance(current, str):
            try:
                current.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise CaptureError("JSON strings must contain valid Unicode scalar values.") from exc
        elif current is None or isinstance(current, (bool, int)):
            continue
        elif isinstance(current, float) and math.isfinite(current):
            continue
        else:
            raise CaptureError("Capture must contain finite JSON values.")


def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as exc:
        raise CaptureError("Capture must contain finite, acyclic JSON values.") from exc


def _digest(value: Any) -> str:
    try:
        return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()
    except UnicodeEncodeError as exc:
        raise CaptureError("JSON strings must contain valid Unicode scalar values.") from exc


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value: Any, maximum: int = 128) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum


def _uint(value: Any, *, string_only: bool = True) -> int:
    if not string_only and _is_int(value):
        result = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value):
        result = int(value)
    else:
        raise ValueError("expected a nonnegative decimal integer string")
    if not 0 <= result <= MAX_UINT64:
        raise ValueError("integer is outside unsigned 64-bit range")
    return result


def _fraction(value: Any) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("expected a finite decimal number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("expected a finite decimal number")
    if isinstance(value, str) and not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
        raise ValueError("expected a finite decimal number")
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("expected a finite decimal number") from exc


def _decimal(value: Fraction | int, places: int | None = 8) -> str:
    """Truncate display ratios; places=None retains a known terminating decimal."""
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    sign = "-" if value < 0 else ""
    numerator = abs(value.numerator)
    whole, remainder = divmod(numerator, value.denominator)
    digits = []
    while remainder and (places is None or len(digits) < places):
        digit, remainder = divmod(remainder * 10, value.denominator)
        digits.append(str(digit))
    return f"{sign}{whole}." + "".join(digits)


def _policy(capture_policy: Any = None, override: Any = None) -> dict:
    result = deepcopy(DEFAULT_POLICY)
    for supplied in (capture_policy, override):
        if supplied is None:
            continue
        if not isinstance(supplied, dict):
            raise CaptureError("Policy must be an object.")
        _validate_json(supplied)
        unknown = set(supplied) - set(DEFAULT_POLICY)
        if unknown:
            raise CaptureError("Unsupported policy fields: " + ", ".join(sorted(map(str, unknown))))
        result.update(deepcopy(supplied))
    if not _text(result["operation"], 256):
        raise CaptureError("Policy operation must be a nonempty string of at most 256 characters.")
    for key in ("budget_ns", "nested_min_ns", "absolute_tolerance_ns"):
        try:
            result[key] = str(_uint(result[key], string_only=False))
        except ValueError as exc:
            raise CaptureError(f"Policy {key}: {exc}.") from exc
    if not _is_int(result["warmup_count"]) or not 0 <= result["warmup_count"] <= MAX_EVENTS:
        raise CaptureError("Policy warmup_count must be an integer from 0 to 100000.")
    if not isinstance(result["comparison_metric"], str) or result["comparison_metric"] not in {"median_ns", "p95_ns", "max_ns"}:
        raise CaptureError("Policy comparison_metric must be median_ns, p95_ns, or max_ns.")
    for key, upper in (("nested_share_threshold", 1), ("relative_tolerance", 1000)):
        try:
            number = _fraction(result[key])
        except ValueError as exc:
            raise CaptureError(f"Policy {key}: {exc}.") from exc
        if not 0 <= number <= upper:
            raise CaptureError(f"Policy {key} must be between 0 and {upper}.")
        # Preserve the supplied decimal exactly; JSON numeric inputs already
        # have their caller-supplied precision. Fraction drives comparisons.
        if isinstance(result[key], str):
            result[key] = _decimal(number, places=None)
    _canonical(result)
    return result


class _Issues:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.total = 0
        self._seen: set[str] = set()
        self.codes: set[str] = set()

    def add(self, code: str, message: str, event_ids=(), scope: str = "capture") -> None:
        self.codes.add(code)
        item = {"code": code, "message": message,
                "event_ids": sorted(set(str(x) for x in event_ids if x)), "scope": scope}
        key = _canonical(item)
        if key in self._seen:
            return
        self.total += 1
        if len(self.items) < MAX_ISSUES:
            self._seen.add(key)
            self.items.append(item)

    def output(self) -> list[dict]:
        items = list(self.items)
        if self.total > len(items):
            items.append({"code": "additional_issues", "message":
                          f"{self.total - len(items)} additional data-quality issues are not individually listed.",
                          "event_ids": [], "scope": "capture"})
        return items


def _normalize(capture: dict) -> tuple[dict, list[dict], _Issues, int]:
    if not isinstance(capture, dict):
        raise CaptureError("Capture must be a JSON object.")
    if not isinstance(capture.get("manifest"), dict):
        raise CaptureError("Capture requires a manifest object.")
    if not isinstance(capture.get("events"), list):
        raise CaptureError("Capture requires an events array.")
    if len(capture["events"]) > MAX_EVENTS:
        raise CaptureError(f"Capture exceeds the supported {MAX_EVENTS} event limit.")
    _validate_json(capture)
    _canonical(capture)
    manifest = deepcopy(capture["manifest"])
    if not _text(manifest.get("run_id"), 128):
        raise CaptureError("Manifest run_id must be a nonempty opaque ID of at most 128 characters.")
    issues = _Issues()
    if manifest.get("schema_version") != "casebook.manifest.v1":
        issues.add("manifest_version", "Unsupported or missing manifest schema version.")
    for key in ("run_id", "label", "target_session_id", "clock_domain_id", "workload_id",
                "response_contract", "instrumentation_version", "source_revision", "provenance_note"):
        if not _text(manifest.get(key), 8192 if key == "provenance_note" else 256):
            issues.add("manifest_field", f"Manifest field {key} is missing or invalid.")
    source = manifest.get("source_kind")
    if not isinstance(source, str) or source not in SOURCE_KINDS:
        issues.add("source_kind", "Capture origin is missing or unsupported.")
        manifest["source_kind"] = "unknown"
    event_fixture_marker = any(isinstance(e, dict) and isinstance(e.get("attributes"), dict)
                               and e["attributes"].get("synthetic") is True for e in capture["events"])
    if manifest.get("synthetic") is True or manifest.get("fixture_id") or event_fixture_marker:
        if source != "synthetic_fixture":
            issues.add("origin_conflict", "Fixture metadata conflicts with capture origin; synthetic origin is retained.")
        manifest["source_kind"] = "synthetic_fixture"
    if manifest.get("source_kind") == "synthetic_fixture":
        for key in ("qnx_build_verified", "native_build_verified", "target_execution_verified"):
            if manifest.get(key) is True:
                issues.add("verification_conflict", "A synthetic fixture cannot claim native build or target execution verification.")
            manifest[key] = False
        verification = manifest.get("verification")
        if isinstance(verification, dict):
            for key in ("qnx_build_verified", "native_build_verified", "target_execution_verified"):
                if verification.get(key) is True:
                    issues.add("verification_conflict", "A synthetic fixture cannot claim native build or target execution verification.")
                verification[key] = False
    target = manifest.get("target")
    if not isinstance(target, dict):
        issues.add("target_metadata", "Manifest target must be an object.")
        target = {}
        manifest["target"] = target
    for key in ("os", "version", "architecture", "profile"):
        if not _text(target.get(key), 256):
            issues.add("target_metadata", f"Target metadata {key} is missing or invalid.")
    expected = manifest.get("expected_producers")
    if isinstance(expected, list) and len(expected) > MAX_PRODUCERS:
        raise CaptureError(f"Capture exceeds the supported {MAX_PRODUCERS} producer limit.")
    if (not isinstance(expected, list) or not expected
            or any(not _text(x) for x in expected)
            or len(set(x for x in expected if isinstance(x, str))) != len(expected)):
        issues.add("expected_producers", "Expected producers must be a nonempty list of unique producer IDs.")
        expected = [x for x in (expected or []) if _text(x)] if isinstance(expected, list) else []
    expected_set = set(expected)
    events = []
    by_id: dict[str, list[int]] = defaultdict(list)
    last_sequence: dict[str, int] = {}
    last_timestamp: dict[str, int] = {}
    producer_identity: dict[str, tuple] = {}
    for index, raw in enumerate(capture["events"]):
        source_ref = {"artifact_id": "capture", "source_file": "capture.json",
                      "json_pointer": f"/events/{index}", "record_index": index,
                      "raw_line": None, "record_sha256": _digest(raw)}
        if not isinstance(raw, dict):
            events.append({"event_id": f"invalid-record-{index}", "event_type": "invalid",
                           "ts_ns": None, "source_ref": source_ref, "validation_state": "rejected",
                           "raw_value": raw})
            issues.add("event_shape", f"Event record {index} must be an object.", scope=f"record:{index}")
            continue
        event = deepcopy(raw)
        # Caller-supplied source_ref is not authoritative; the raw object is
        # retained by the store while this reference points into the envelope.
        event["source_ref"] = source_ref
        event["validation_state"] = "accepted"
        event_id = raw.get("event_id")
        eid = event_id if isinstance(event_id, str) else f"invalid-record-{index}"

        def reject(code: str, message: str) -> None:
            event["validation_state"] = "rejected"
            issues.add(code, message, [eid], f"record:{index}")

        if not _text(event_id):
            reject("event_id", "Event ID is missing, empty, or too long.")
            event["event_id"] = eid
        else:
            by_id[event_id].append(index)
        if raw.get("schema_version") != "casebook.capture.v1":
            reject("event_version", "Unsupported or missing event schema version.")
        event_type = raw.get("event_type")
        if not isinstance(event_type, str) or event_type not in EVENT_TYPES:
            reject("event_type", "Unsupported or missing event type is preserved without interpretation.")
        for key in ("run_id", "target_session_id", "clock_domain_id"):
            if not _text(raw.get(key)) or raw.get(key) != manifest.get(key):
                reject("clock_scope" if key != "run_id" else "run_scope",
                       f"Event {key} does not match the manifest; cross-scope subtraction is prohibited.")
        producer = raw.get("producer_id")
        for key in ("producer_id", "process_instance_id"):
            if not _text(raw.get(key)):
                reject("event_identity", f"Event {key} is missing or invalid.")
        for key in ("pid", "tid"):
            if not _is_int(raw.get(key)) or raw[key] < 0:
                reject("event_identity", f"Event {key} must be a nonnegative integer.")
        if not _text(raw.get("process_name"), 256):
            reject("event_identity", "Event process_name must be a nonempty display string.")
        if _text(producer):
            if expected_set and producer not in expected_set:
                reject("unexpected_producer", "Event producer is absent from the manifest's expected producers.")
            identity = (raw.get("process_instance_id"), raw.get("pid"), raw.get("tid"))
            if producer in producer_identity and producer_identity[producer] != identity:
                reject("producer_identity_changed", "A producer ID changed process/thread identity within the run.")
            producer_identity.setdefault(producer, identity)
        sequence = raw.get("sequence")
        if not _is_int(sequence) or sequence < 0:
            reject("sequence", "Producer sequence must be a nonnegative integer.")
        elif _text(producer):
            if producer in last_sequence and sequence <= last_sequence[producer]:
                reject("sequence_order", "Producer sequence is not strictly increasing in original record order.")
            elif producer in last_sequence and sequence != last_sequence[producer] + 1:
                reject("sequence_gap", "Producer sequence has a gap; capture v1 requires consecutive records, including its summary.")
            last_sequence[producer] = sequence
        try:
            stamp = _uint(raw.get("ts_ns"))
            event["ts_ns"] = str(stamp)
            if _text(producer):
                if producer in last_timestamp and stamp < last_timestamp[producer]:
                    reject("timestamp_order", "A producer's monotonic timestamps move backwards.")
                last_timestamp[producer] = stamp
        except ValueError as exc:
            reject("timestamp", f"Invalid event timestamp: {exc}.")
        for key in ("request_id", "span_id", "parent_span_id", "work_item_id", "linked_request_id"):
            if raw.get(key) is not None and not _text(raw.get(key)):
                reject("correlation_id", f"Event {key} is invalid.")
        if isinstance(event_type, str) and event_type in {"ipc.send.enter", "ipc.send.return"}:
            for key in ("request_id", "span_id", "operation"):
                if not _text(raw.get(key), 256 if key == "operation" else 128):
                    reject("send_identity", f"Send event requires a valid {key}.")
        if isinstance(event_type, str) and event_type.startswith("telemetry.") and not _text(raw.get("work_item_id")):
            reject("telemetry_identity", "A telemetry event requires its work-item identity.")
        status = raw.get("status")
        if status is not None and (not isinstance(status, str) or status not in {"ok", "error", "timeout"}):
            reject("event_status", "Event status must be ok, error, timeout, or null.")
        if event_type == "ipc.send.return" and (not isinstance(status, str) or status not in {"ok", "error", "timeout"}):
            reject("return_status", "A send-return event needs an explicit outcome.")
        attributes = raw.get("attributes", {})
        if (not isinstance(attributes, dict) or len(attributes) > 32 or
                any(not isinstance(k, str) or len(k) > 128 or
                    (v is not None and not isinstance(v, (str, int, float, bool))) or
                    (isinstance(v, str) and len(v) > 8192) for k, v in attributes.items())):
            reject("attributes", "Event attributes must be at most 32 bounded scalar fields.")
        events.append(event)
    for eid, indices in by_id.items():
        if len(indices) > 1:
            identical = len({_canonical(capture["events"][i]) for i in indices}) == 1
            for index in indices:
                events[index]["validation_state"] = "rejected"
            issues.add("duplicate_event" if identical else "conflicting_event_id",
                       "Duplicate event IDs are excluded from authoritative aggregation; original records remain inspectable.",
                       [eid])
    good = [e for e in events if e["validation_state"] == "accepted"]
    for boundary in ("run.start", "run.end"):
        if not any(e.get("event_type") == boundary for e in good):
            issues.add("missing_run_boundary", f"Required {boundary} event is absent or invalid.")
    if not events:
        issues.add("empty_capture", "The capture has no events.")
    dropped = 0
    summaries_by_producer: dict[str, list[dict]] = defaultdict(list)
    reported_losses: dict[str, list[int]] = defaultdict(list)
    original_counts: Counter[str] = Counter()
    for event in events:
        producer = event.get("producer_id")
        if not _text(producer):
            continue
        if event.get("event_type") != "capture.summary":
            original_counts[producer] += 1
        else:
            attrs = event.get("attributes")
            if isinstance(attrs, dict) and _is_int(attrs.get("dropped_events")) and attrs["dropped_events"] >= 0:
                reported_losses[producer].append(attrs["dropped_events"])
            if event["validation_state"] == "accepted":
                summaries_by_producer[producer].append(event)
    for producer in sorted(expected_set):
        # Preserve the explicitly reported loss even when the corresponding
        # summary is rejected for a sequence gap caused by that loss. Multiple
        # summaries do not multiply a producer's count; their ambiguity remains
        # a data-quality issue. This is reported loss, not an authenticity claim.
        dropped += max(reported_losses.get(producer, [0]))
        summaries = summaries_by_producer.get(producer, [])
        if len(summaries) != 1:
            issues.add("missing_summary" if not summaries else "duplicate_summary",
                       f"Producer {producer} requires exactly one valid capture.summary.",
                       [e["event_id"] for e in summaries], f"producer:{producer}")
            continue
        summary = summaries[0]
        attrs = summary.get("attributes", {})
        losses = attrs.get("dropped_events")
        if not _is_int(losses) or losses < 0:
            issues.add("summary_counter", f"Producer {producer} has no valid dropped_events counter.",
                       [summary["event_id"]], f"producer:{producer}")
        else:
            if losses:
                issues.add("dropped_events", f"Producer {producer} reports {losses} dropped events.",
                           [summary["event_id"]], f"producer:{producer}")
        if attrs.get("flush_complete") is not True:
            issues.add("incomplete_flush", f"Producer {producer} did not confirm a complete flush.",
                       [summary["event_id"]], f"producer:{producer}")
        if "recorded_events" in attrs and (not _is_int(attrs["recorded_events"]) or attrs["recorded_events"] < 0):
            issues.add("summary_counter", "Summary recorded_events must be a nonnegative integer.",
                       [summary["event_id"]], f"producer:{producer}")
        elif "recorded_events" in attrs and attrs["recorded_events"] != original_counts[producer]:
            issues.add("summary_count_mismatch", "Summary recorded_events disagrees with the number of original producer records excluding the summary.",
                       [summary["event_id"]], f"producer:{producer}")
    return manifest, events, issues, dropped


def _spans(events: list[dict], issues: _Issues) -> list[dict]:
    pairs: dict[tuple, list[dict]] = defaultdict(list)
    contexts: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        span_id = event.get("span_id")
        if not _text(span_id):
            continue
        contexts[span_id].append(event)
        if isinstance(event.get("event_type"), str) and event["event_type"] in {"ipc.send.enter", "ipc.send.return"} and _text(event.get("producer_id")):
            run_id = event.get("run_id") if isinstance(event.get("run_id"), str) else "invalid-run"
            pairs[(run_id, event["producer_id"], span_id)].append(event)
    owners: dict[str, set[str]] = defaultdict(set)
    for _, producer, span_id in pairs:
        owners[span_id].add(producer)
    context_ids_by_span = {sid: sorted({e["event_id"] for e in records})[:256]
                           for sid, records in contexts.items()}
    spans = []
    ambiguous_seen = set()
    for key, records in pairs.items():
        _, producer, span_id = key
        if len(owners[span_id]) > 1:
            if span_id in ambiguous_seen:
                continue
            ambiguous_seen.add(span_id)
        enters = [e for e in records if e["event_type"] == "ipc.send.enter"]
        returns = [e for e in records if e["event_type"] == "ipc.send.return"]
        anchor = enters[0] if enters else records[0]
        context_ids = context_ids_by_span[span_id]
        span = {"span_id": span_id, "parent_span_id": anchor.get("parent_span_id") if _text(anchor.get("parent_span_id")) else None,
                "request_id": anchor.get("request_id") if _text(anchor.get("request_id")) else None,
                "process_name": anchor.get("process_name") if _text(anchor.get("process_name"), 256) else "unknown",
                "producer_id": producer, "operation": anchor.get("operation") if _text(anchor.get("operation"), 256) else "unknown",
                "start_ns": None, "end_ns": None, "duration_ns": None,
                "status": "inconclusive", "event_ids": context_ids,
                "linked_request_id": anchor.get("linked_request_id") if _text(anchor.get("linked_request_id")) else None,
                "work_item_id": anchor.get("work_item_id") if _text(anchor.get("work_item_id")) else None,
                "source_kind": anchor.get("source_kind")}
        valid = True
        if len(enters) != 1 or len(returns) != 1:
            issues.add("incomplete_span" if not enters or not returns else "ambiguous_span",
                       f"Span {span_id} requires exactly one send-enter and one send-return event.",
                       context_ids, f"span:{span_id}")
            valid = False
        if len(owners[span_id]) > 1:
            issues.add("span_identity_collision", f"Logical span {span_id} has more than one sending producer.",
                       context_ids, f"span:{span_id}")
            valid = False
        if any(e["validation_state"] != "accepted" for e in records):
            valid = False
        if len(enters) == len(returns) == 1:
            enter, end = enters[0], returns[0]
            for field in ("request_id", "parent_span_id", "linked_request_id", "operation", "work_item_id"):
                if enter.get(field) != end.get(field):
                    issues.add("pair_identity", f"Paired send events disagree on {field}.", context_ids, f"span:{span_id}")
                    valid = False
            if valid:
                start_time, end_time = int(enter["ts_ns"]), int(end["ts_ns"])
                if end_time < start_time:
                    issues.add("negative_interval", "Send-return precedes send-enter within a span.",
                               context_ids, f"span:{span_id}")
                    valid = False
                else:
                    span.update(start_ns=str(start_time), end_ns=str(end_time),
                                duration_ns=str(end_time - start_time), status=end["status"])
            if not valid:
                for field, event in (("start_ns", enter), ("end_ns", end)):
                    if event["validation_state"] == "accepted":
                        span[field] = event["ts_ns"]
        elif len(enters) == 1 and enters[0]["validation_state"] == "accepted":
            span["start_ns"] = enters[0]["ts_ns"]
        elif len(returns) == 1 and returns[0]["validation_state"] == "accepted":
            span["end_ns"] = returns[0]["ts_ns"]
        spans.append(span)
    by_id = {s["span_id"]: s for s in spans}
    for span in spans:
        parent = span["parent_span_id"]
        if parent is not None and parent not in by_id:
            issues.add("missing_parent", f"Declared synchronous parent {parent} is absent.",
                       span["event_ids"], f"span:{span['span_id']}")
        if parent in by_id and by_id[parent]["request_id"] != span["request_id"]:
            issues.add("lineage_request", "A synchronous child and parent have different request identities.",
                       span["event_ids"], f"span:{span['span_id']}")
        if parent in by_id and span["duration_ns"] is not None and by_id[parent]["duration_ns"] is not None:
            parent_span = by_id[parent]
            if int(span["start_ns"]) < int(parent_span["start_ns"]) or int(span["end_ns"]) > int(parent_span["end_ns"]):
                issues.add("child_outside_parent", "A declared synchronous child extends outside its immediate parent's observed interval; overlap measurements are clipped.",
                           span["event_ids"], f"span:{span['span_id']}")
    # Iterative graph traversal prevents hostile deep lineage exhausting the
    # Python recursion stack. Completed paths are visited only once.
    finished: set[str] = set()
    depths: dict[str, int] = {}
    for origin in by_id:
        path: list[str] = []
        positions: dict[str, int] = {}
        node = origin
        while node in by_id and node not in finished:
            if node in positions:
                cycle = path[positions[node]:]
                issues.add("lineage_cycle", "Synchronous span lineage contains a cycle.",
                           [eid for sid in cycle for eid in by_id[sid]["event_ids"]])
                for sid in cycle:
                    by_id[sid]["status"] = "inconclusive"
                    by_id[sid]["duration_ns"] = None
                break
            positions[node] = len(path)
            path.append(node)
            if len(path) > MAX_SPAN_DEPTH:
                raise CaptureError(f"Capture exceeds the supported synchronous span depth of {MAX_SPAN_DEPTH}.")
            node = by_id[node]["parent_span_id"]
        for sid in reversed(path):
            depths[sid] = depths.get(by_id[sid]["parent_span_id"], 0) + 1
            if depths[sid] > MAX_SPAN_DEPTH:
                raise CaptureError(f"Capture exceeds the supported synchronous span depth of {MAX_SPAN_DEPTH}.")
        finished.update(path)
    spans.sort(key=lambda s: (int(s["start_ns"]) if s["start_ns"] is not None else MAX_UINT64 + 1,
                             str(s["request_id"]), s["span_id"], s["producer_id"]))
    return spans


def _union(intervals: list[tuple[int, int]]) -> int:
    if not intervals:
        return 0
    total = 0
    left, right = sorted(intervals)[0]
    for start, end in sorted(intervals)[1:]:
        if start <= right:
            right = max(right, end)
        else:
            total += right - left
            left, right = start, end
    return total + right - left


def _functional(capture: dict, root_ids: set[str], events: list[dict],
                root_spans: list[dict], evidence_complete: bool) -> dict:
    rows = capture.get("responses")
    response_results: list[dict] = []
    missing = set(root_ids)
    seen: Counter[str] = Counter()
    malformed = 0
    mismatched, errored, unexpected = set(), set(), set()
    incomplete = False
    if not isinstance(rows, list):
        rows = []
        incomplete = True
    for row in rows:
        if not isinstance(row, dict) or not _text(row.get("request_id")):
            malformed += 1
            incomplete = True
            continue
        rid = row["request_id"]
        seen[rid] += 1
        missing.discard(rid)
        if rid not in root_ids:
            unexpected.add(rid)
        state = "pass"
        if "expected" not in row or "actual" not in row or not isinstance(row.get("status"), str) or row.get("status") not in {"ok", "error", "timeout"}:
            state = "inconclusive"
            incomplete = True
        elif row["status"] != "ok":
            state = "fail"
            errored.add(rid)
        elif _canonical(row["expected"]) != _canonical(row["actual"]):
            state = "fail"
            mismatched.add(rid)
        response_results.append({"request_id": rid, "expected": deepcopy(row.get("expected")),
                                 "actual": deepcopy(row.get("actual")), "status": row.get("status"), "state": state})
    duplicates = sorted(rid for rid, count in seen.items() if count > 1)
    response_by_id = {row["request_id"]: row for row in response_results}
    root_span_ids = {span["span_id"] for span in root_spans}
    event_conflicts = []
    for event in events:
        if (event["validation_state"] != "accepted" or event.get("event_type") != "ipc.send.return"
                or event.get("span_id") not in root_span_ids):
            continue
        row = response_by_id.get(event.get("request_id"))
        if row is None:
            continue
        actual = row.get("actual")
        if (isinstance(actual, dict) and "value" in actual
                and not isinstance(event.get("result"), (dict, list))):
            actual = actual["value"]
        mismatch = event.get("status") != row.get("status")
        if event.get("status") == "ok" and event.get("result") is not None:
            mismatch = mismatch or _canonical(event["result"]) != _canonical(actual)
        if mismatch:
            event_conflicts.append(event["event_id"])
            row["state"] = "fail"
            mismatched.add(row["request_id"])
    rstate = "pass"
    if duplicates or mismatched or errored or unexpected:
        rstate = "fail"
    elif incomplete or missing or not root_ids:
        rstate = "inconclusive"
    response_results.sort(key=lambda r: (r["request_id"], _canonical(r)))
    responses = {"state": rstate, "expected_requests": len(root_ids), "checked": len(response_results),
                 "passed": sum(r["state"] == "pass" for r in response_results),
                 "mismatched_ids": sorted(mismatched), "missing_ids": sorted(missing),
                 "unexpected_ids": sorted(unexpected), "duplicate_ids": duplicates,
                 "error_ids": sorted(errored), "invalid_records": malformed, "results": response_results}
    responses["event_conflict_ids"] = sorted(event_conflicts)

    supplied = capture.get("telemetry")
    names = ("expected_ids", "accepted_ids", "completed_ids", "failed_ids", "rejected_ids")
    arrays: dict[str, list[str]] = {}
    problems = []
    t_incomplete = not isinstance(supplied, dict)
    supplied = supplied if isinstance(supplied, dict) else {}
    for name in names:
        value = supplied.get(name)
        if not isinstance(value, list) or any(not _text(x) for x in value):
            t_incomplete = True
            arrays[name] = []
            problems.append(f"Missing or invalid {name} ledger.")
        else:
            arrays[name] = list(value)
    duplicates_by_stage = {name: sorted(x for x, count in Counter(values).items() if count > 1)
                           for name, values in arrays.items()}
    expected, accepted, completed, failed, rejected = (set(arrays[name]) for name in names)
    outstanding = accepted - completed - failed
    unaccounted = expected - accepted - rejected
    unexpected_items = (accepted | completed | failed | rejected) - expected
    terminal_conflicts = completed & failed
    admission_conflicts = accepted & rejected
    unaccepted_terminal = (completed | failed) - accepted
    drain = supplied.get("drain_complete")
    if not isinstance(drain, bool):
        t_incomplete = True
        problems.append("An explicit drain_complete boolean is required.")
    capacity = supplied.get("queue_capacity")
    overflow = supplied.get("overflow_policy")
    if not _is_int(capacity) or capacity < 0:
        t_incomplete = True
        problems.append("A nonnegative queue_capacity is required.")
    if not _text(overflow, 128):
        t_incomplete = True
        problems.append("An explicit overflow_policy is required.")
    event_discrepancies = []
    event_ledger_incomplete = False
    event_conflict_failure = False
    event_outcome_failures = []
    event_ledgers: dict[str, list[str]] = defaultdict(list)
    stage_fields = {"telemetry.enqueue": "accepted_ids", "telemetry.complete": "completed_ids",
                    "telemetry.failed": "failed_ids", "telemetry.rejected": "rejected_ids"}
    any_terminal_evidence = False
    for event in events:
        kind = event.get("event_type")
        if event["validation_state"] != "accepted" or not isinstance(kind, str):
            continue
        if kind.startswith("telemetry.") and event.get("status") in {"error", "timeout"}:
            event_outcome_failures.append(event["event_id"])
        if kind in stage_fields and _text(event.get("work_item_id")):
            any_terminal_evidence = True
            event_ledgers[stage_fields[kind]].append(event["work_item_id"])
    if any_terminal_evidence:
        for field in stage_fields.values():
            observed = Counter(event_ledgers[field])
            declared = Counter(arrays[field])
            if observed != declared:
                item = {"stage": field, "observed_event_ids": list(event_ledgers[field]),
                        "declared_item_ids": list(arrays[field])}
                event_discrepancies.append(item)
                if not evidence_complete and not any(observed[x] > declared[x] for x in observed):
                    event_ledger_incomplete = True
                else:
                    # Missing evidence in one stage cannot erase an observed
                    # surplus or contradiction in another independent stage.
                    event_conflict_failure = True
    if event_discrepancies:
        problems.append("Telemetry event identities and the separate ledger do not agree.")
    if event_outcome_failures:
        problems.append("Telemetry events explicitly report an error or timeout.")
    payload_state = "not_applicable"
    sink_records = supplied.get("sink_records")
    sink_issues, normalized_sink = [], []
    sink_failed = False
    sink_incomplete = False
    if "sink_records" in supplied:
        if not isinstance(sink_records, list):
            sink_incomplete = True
            sink_issues.append("sink_records must be an array.")
        else:
            sink_seen: Counter[str] = Counter()
            for record in sink_records:
                if not isinstance(record, dict) or not _text(record.get("work_item_id")):
                    sink_incomplete = True
                    sink_issues.append("A sink record has no valid work-item identity.")
                    continue
                item = record["work_item_id"]
                sink_seen[item] += 1
                normalized_sink.append(deepcopy(record))
                if "expected_value" not in record or "actual_value" not in record or not _is_int(record.get("deliveries")):
                    sink_incomplete = True
                    sink_issues.append(f"Sink item {item} lacks explicit payload or delivery evidence.")
                elif (record["deliveries"] != 1 or _canonical(record["expected_value"]) != _canonical(record["actual_value"])):
                    sink_failed = True
                    sink_issues.append(f"Sink item {item} has a payload mismatch or delivery count other than one.")
                if item not in expected:
                    sink_failed = True
                    sink_issues.append(f"Sink item {item} was not expected.")
            if any(count > 1 for count in sink_seen.values()):
                sink_failed = True
                sink_issues.append("Sink evidence duplicates a work-item identity.")
            if completed - set(sink_seen):
                sink_incomplete = True
                sink_issues.append("Completed work items are missing sink evidence.")
            if set(sink_seen) - completed:
                sink_failed = True
                sink_issues.append("Sink effects exist for items not recorded as successfully completed.")
        payload_state = "fail" if sink_failed else "inconclusive" if sink_incomplete else "pass"
    known_failure = (any(duplicates_by_stage.values()) or failed or rejected or outstanding or
                     unaccounted or unexpected_items or terminal_conflicts or admission_conflicts or
                     unaccepted_terminal or drain is False or event_conflict_failure or
                     event_outcome_failures or sink_failed)
    # Missing ledgers do not prove loss; they prevent a verdict. Known duplicate
    # or failure records still establish an independent failure.
    if t_incomplete:
        known_failure = (any(duplicates_by_stage.values()) or failed or rejected or
                         terminal_conflicts or admission_conflicts or unaccepted_terminal or drain is False or
                         event_conflict_failure or event_outcome_failures or sink_failed)
    if known_failure:
        tstate = "fail"
    elif t_incomplete or event_ledger_incomplete or sink_incomplete:
        tstate = "inconclusive"
    elif not expected:
        tstate = "not_applicable"
    else:
        tstate = "pass"
    telemetry = {"state": tstate, **arrays, "expected": len(expected), "accepted": len(accepted),
                 "completed": len(completed), "failed": len(failed), "rejected": len(rejected),
                 "outstanding_ids": sorted(outstanding), "unaccounted_ids": sorted(unaccounted),
                 "unexpected_ids": sorted(unexpected_items), "duplicate_ids": duplicates_by_stage,
                 "conflicting_ids": sorted(terminal_conflicts | admission_conflicts),
                 "unaccepted_completion_ids": sorted(unaccepted_terminal), "drain_complete": drain,
                 "queue_capacity": capacity, "overflow_policy": overflow, "issues": problems,
                 "event_discrepancies": event_discrepancies, "event_error_ids": sorted(event_outcome_failures),
                 "sink_records": normalized_sink,
                 "payload_state": payload_state, "payload_issues": sink_issues,
                 "verification_scope": "Work-item identity and recorded sink payloads" if "sink_records" in supplied else
                                       "Work-item identity; sink payload evidence was not supplied",
                 "contract": "Each expected item is accepted and completed exactly once; errors, rejected work and undrained items prevent a successful fix verdict."}
    state = _combine_states([rstate, tstate])
    return {"state": state, "responses": responses, "telemetry": telemetry}


def _combine_states(states: list[str]) -> str:
    if "fail" in states:
        return "fail"
    if "inconclusive" in states:
        return "inconclusive"
    if all(s == "not_applicable" for s in states):
        return "not_applicable"
    return "pass"


def _finding(analysis_id: str, rule: str, *, state: str, severity: str, title: str,
             observation: str, hypothesis: str | None = None, next_check: str = "",
             request_id=None, span_id=None, event_ids=(), metrics=None, limitations=(),
             evidence_class: str = "observed") -> dict:
    result = {"analysis_id": analysis_id, "rule_id": rule, "rule_version": 1,
              "severity": severity, "state": state, "evidence_class": evidence_class,
              "title": title, "observation": observation, "hypothesis": hypothesis,
              "next_check": next_check, "request_id": request_id, "span_id": span_id,
              "event_ids": sorted(set(event_ids)), "metrics": metrics or {}, "limitations": list(limitations)}
    result["finding_id"] = "finding-" + _digest(result)[:24]
    return result


def analyze_capture(capture: dict, policy: dict | None = None) -> dict:
    """Analyze one immutable capture; no I/O, network, subprocess or mutation."""
    manifest, events, issues, dropped = _normalize(capture)
    resolved_policy = _policy(capture.get("policy"), policy)
    policy_hash = _digest(resolved_policy)
    capture_digest = _digest(capture)
    analysis_id = "analysis-" + _digest({"engine": ENGINE_VERSION, "capture": capture_digest,
                                        "policy": policy_hash})[:24]
    spans = _spans(events, issues)
    execution_failures = []
    for event in events:
        if event["validation_state"] != "accepted":
            continue
        if event.get("status") in {"error", "timeout"}:
            kind = "run_end" if event.get("event_type") == "run.end" else event["event_type"]
            execution_failures.append({"kind": kind, "event_id": event["event_id"], "value": event["status"]})
        if event.get("event_type") == "capture.summary":
            attrs = event.get("attributes", {})
            for key in ("receive_errors", "reply_errors"):
                if key in attrs and (not _is_int(attrs[key]) or attrs[key] < 0):
                    issues.add("summary_counter", f"Summary {key} must be a nonnegative integer.", [event["event_id"]])
                elif attrs.get(key, 0) > 0:
                    execution_failures.append({"kind": key, "event_id": event["event_id"], "value": attrs[key]})
    seen_capture_statuses = set()
    for scope, capture_status in (("manifest.capture_status", manifest.get("capture_status")),
                                  ("capture_status", capture.get("capture_status"))):
        if capture_status is None:
            continue
        if not isinstance(capture_status, dict):
            issues.add("capture_status", "Capture status must be an object when provided.", scope=scope)
        else:
            status_key = _canonical(capture_status)
            if status_key in seen_capture_statuses:
                continue
            seen_capture_statuses.add(status_key)
            error = capture_status.get("run_error", False)
            interrupted = capture_status.get("interrupted", False)
            if not isinstance(error, (bool, int)):
                issues.add("capture_status", "run_error must be a boolean/integer.", scope=scope)
            elif error:
                execution_failures.append({"kind": "manifest_run_error" if scope.startswith("manifest.") else "capture_run_error",
                                           "event_id": None, "value": error, "source": scope})
            if not isinstance(interrupted, bool):
                issues.add("capture_status", "interrupted must be a boolean.", scope=scope)
            elif interrupted:
                execution_failures.append({"kind": "capture_interrupted", "event_id": None, "value": True, "source": scope})
    source_kind = manifest.get("source_kind", "unknown")
    for span in spans:
        span["source_kind"] = source_kind
    by_id = {s["span_id"]: s for s in spans}
    children: dict[str, list[dict]] = defaultdict(list)
    for span in spans:
        if span["parent_span_id"] is not None:
            children[span["parent_span_id"]].append(span)
    roots = [s for s in spans if s["parent_span_id"] is None and s["linked_request_id"] is None]
    selected = [s for s in roots if s["operation"] == resolved_policy["operation"]]
    if not selected:
        issues.add("no_matching_requests", "No root IPC requests match the configured operation.")
    root_ids = {s["request_id"] for s in roots if _text(s["request_id"])}
    declared_count = manifest.get("request_count")
    if declared_count is not None and (not _is_int(declared_count) or declared_count < 0 or declared_count != len(roots)):
        issues.add("request_count_mismatch", "The manifest's request_count does not match observed root request attempts.")
    roots_by_request: dict[str, list[dict]] = defaultdict(list)
    for span in selected:
        roots_by_request[span["request_id"]].append(span)
    for rid, matching_roots in roots_by_request.items():
        if len(matching_roots) > 1:
            issues.add("request_identity_collision", "More than one selected root exchange has the same request identity.",
                       [eid for s in matching_roots for eid in s["event_ids"]][:256],
                       f"request:{rid}")
    findings, requests = [], []
    budget = int(resolved_policy["budget_ns"])
    for index, root in enumerate(selected):
        descendants, visited = [], {root["span_id"]}
        pending = list(children.get(root["span_id"], []))
        while pending:
            child = pending.pop()
            if child["span_id"] in visited:
                continue
            visited.add(child["span_id"])
            descendants.append(child)
            pending.extend(children.get(child["span_id"], []))
        descendants.sort(key=lambda s: (int(s["start_ns"]) if s["start_ns"] is not None else MAX_UINT64 + 1, s["span_id"]))
        warmup = index < resolved_policy["warmup_count"]
        duration = int(root["duration_ns"]) if root["duration_ns"] is not None else None
        over = duration > budget if duration is not None and root["status"] == "ok" else None
        request = {key: deepcopy(root[key]) for key in ("request_id", "span_id", "operation", "process_name",
                   "start_ns", "end_ns", "duration_ns", "status", "event_ids")}
        request.update(budget_ns=str(budget), over_budget=over, warmup=warmup,
                       included_in_metrics=not warmup and root["status"] == "ok",
                       spans=[deepcopy(root)] + deepcopy(descendants))
        requests.append(request)
        if over and not warmup:
            findings.append(_finding(analysis_id, "R001", state="fail", severity="error",
                title="Request latency budget exceeded",
                observation=f"Request {root['request_id']} took {duration} ns against a {budget} ns configured budget.",
                next_check="Inspect the linked call interval and correlated nested requests, then verify a reviewed change with the same workload.",
                request_id=root["request_id"], span_id=root["span_id"], event_ids=root["event_ids"],
                metrics={"duration_ns": str(duration), "budget_ns": str(budget), "overrun_ns": str(duration - budget)},
                limitations=["Measured application-call elapsed time does not identify a kernel scheduling cause."]))
        if duration is not None and duration > 0 and root["status"] == "ok":
            start, end = int(root["start_ns"]), int(root["end_ns"])
            intervals, child_evidence = [], []
            for child in descendants:
                if child["duration_ns"] is None or child["status"] != "ok" or child["request_id"] != root["request_id"]:
                    continue
                cstart, cend = int(child["start_ns"]), int(child["end_ns"])
                left, right = max(start, cstart), min(end, cend)
                if right > left:
                    intervals.append((left, right))
                    child_evidence.extend(child["event_ids"])
            occupied = _union(intervals)
            share = Fraction(occupied, duration)
            request["nested_overlap_ns"] = str(occupied)
            request["nested_share"] = _decimal(share)
            if (intervals and occupied >= int(resolved_policy["nested_min_ns"]) and
                    share >= _fraction(resolved_policy["nested_share_threshold"]) and not warmup):
                findings.append(_finding(analysis_id, "R002", state="pass", severity="warning" if over else "info",
                    title="Substantial nested IPC interval observed",
                    observation=f"The union of correlated synchronous child intervals occupies {occupied} ns ({_decimal(share * 100, 4)}%) of this request's observed interval.",
                    hypothesis="The nested dependency may contribute to response delay. Determine whether its work must complete before the main reply.",
                    next_check="Review the referenced child operations and preserve response and work-item correctness when evaluating a change.",
                    request_id=root["request_id"], span_id=root["span_id"],
                    event_ids=root["event_ids"] + child_evidence,
                    metrics={"overlap_ns": str(occupied), "parent_duration_ns": str(duration),
                             "share": _decimal(share), "share_percent": _decimal(share * 100, 4), "is_release_gate": False},
                    limitations=["This is interval occupancy, not CPU time or proof of causality.",
                                 "Overlapping child intervals are counted once."]))
        else:
            request["nested_overlap_ns"] = None
            request["nested_share"] = None
    functional = _functional(capture, root_ids, events, roots, issues.total == 0)
    if execution_failures:
        findings.append(_finding(analysis_id, "R003", state="fail", severity="error",
            title="Capture reports a runtime failure",
            observation="The capture explicitly reports an operation, run or collector error. Successful request timing cannot override this failure.",
            next_check="Inspect the referenced event outcomes, run.end, capture status and producer error counters before claiming a successful run.",
            event_ids=[item["event_id"] for item in execution_failures if item["event_id"]],
            metrics={"execution_failures": execution_failures}, evidence_class="observed"))
    for issue in issues.output():
        findings.append(_finding(analysis_id, "R003", state="inconclusive", severity="warning",
            title="Evidence limitation: " + issue["code"].replace("_", " "),
            observation=issue["message"], next_check="Inspect the original records and recapture or correct the documented source issue; do not synthesize missing events.",
            event_ids=issue["event_ids"], metrics={"code": issue["code"], "scope": issue["scope"]},
            evidence_class="insufficient_evidence"))
    measured = sorted(int(r["duration_ns"]) for r in requests if r["included_in_metrics"])
    median = None
    if measured:
        middle = len(measured) // 2
        median = _decimal(Fraction(measured[middle - 1] + measured[middle], 2)) if len(measured) % 2 == 0 else str(measured[middle])
    p95 = str(measured[(95 * len(measured) + 99) // 100 - 1]) if len(measured) >= 100 else None
    complete = sum(r["status"] in {"ok", "error", "timeout"} for r in requests)
    error_count = sum(r["status"] in {"error", "timeout"} for r in requests)
    budget_misses = sum(r["over_budget"] is True and not r["warmup"] for r in requests)
    quality_state = "pass" if issues.total == 0 else "inconclusive"
    states = [quality_state, functional["state"]]
    if budget_misses or error_count or execution_failures:
        states.append("fail")
    if not measured:
        states.append("inconclusive")
    summary = {"state": _combine_states(states), "total_requests": len(requests),
               "complete_requests": complete, "successful_requests": sum(r["status"] == "ok" for r in requests),
               "incomplete_requests": len(requests) - complete, "error_requests": error_count,
               "runtime_errors": len(execution_failures),
               "budget_misses": budget_misses, "median_ns": median, "p95_ns": p95,
               "max_ns": str(measured[-1]) if measured else None, "budget_ns": str(budget),
               "latency_sample_count": len(measured), "warmup_requests": sum(r["warmup"] for r in requests),
               "metric_definition": "application_msgsend_elapsed_ns",
               "sample_policy": "Complete successful root requests, excluding the declared warmup_count; errors and incomplete attempts remain in totals.",
               "p95_method": "nearest_rank", "p95_min_samples": 100}
    findings.sort(key=lambda f: (f["rule_id"], str(f["request_id"] or ""), str(f["span_id"] or ""), f["finding_id"]))
    accepted = sum(e["validation_state"] == "accepted" for e in events)
    result = {"schema_version": "casebook.analysis.v1", "engine_version": ENGINE_VERSION,
              "analysis_id": analysis_id, "run_id": manifest.get("run_id", "unknown"),
              "manifest": manifest, "policy": resolved_policy, "policy_hash": policy_hash,
              "source_kind": source_kind, "capture_digest": capture_digest,
              "quality": {"state": quality_state, "issues": issues.output(), "issue_count": issues.total,
                          "accepted_events": accepted, "rejected_events": len(events) - accepted,
                          "incomplete_spans": sum(s["status"] == "inconclusive" for s in spans),
                          "dropped_events": dropped,
                          "drop_count_complete": not bool(issues.codes & {"missing_summary", "duplicate_summary", "summary_counter"})},
              "summary": summary, "requests": requests, "spans": spans, "findings": findings,
              "functional": functional, "execution": {"state": "fail" if execution_failures else "pass",
                                                        "failures": execution_failures},
              "events": events, "limitations": list(LIMITATIONS)}
    result["content_digest"] = _digest(result)
    return result


def validate_capture(capture: dict) -> list[dict]:
    """Return evidence-quality issues; structurally unusable input raises."""
    return analyze_capture(capture)["quality"]["issues"]


def _metric_difference(baseline: Any, candidate: Any) -> dict:
    result = {"baseline": baseline, "candidate": candidate, "delta_ns": None, "change_percent": None}
    if baseline is None or candidate is None:
        return result
    b, c = _fraction(baseline), _fraction(candidate)
    result["delta_ns"] = _decimal(c - b, places=None)
    result["change_percent"] = _decimal((c - b) * 100 / b, places=6) if b != 0 else None
    return result


def _validate_comparison_input(label: str, item: Any) -> None:
    """Validate the fields used below without treating saved conclusions as captures."""
    if not isinstance(item, dict) or item.get("schema_version") != "casebook.analysis.v1":
        raise CaptureError(f"Comparison {label} must be a Casebook analysis.")
    # Analyses wrap preserved response payloads a few levels deeper than the
    # original capture. Allow those wrappers while retaining a hard bound.
    _validate_json(item, max_depth=MAX_JSON_DEPTH + 8)
    _canonical(item)

    def invalid(field: str) -> None:
        raise CaptureError(f"Comparison {label} has an invalid {field}.")

    for key in ("manifest", "policy", "summary", "quality", "functional"):
        if not isinstance(item.get(key), dict):
            invalid(key)
    if not isinstance(item["manifest"].get("target"), dict):
        invalid("manifest.target")
    _policy(item["policy"])
    for key in ("median_ns", "p95_ns", "max_ns"):
        value = item["summary"].get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            invalid("summary." + key)
        try:
            number = _fraction(value)
        except ValueError as exc:
            raise CaptureError(f"Comparison {label} has an invalid summary.{key}.") from exc
        if not 0 <= number <= MAX_UINT64:
            invalid("summary." + key)
    for key in ("total_requests", "budget_misses", "error_requests", "incomplete_requests", "latency_sample_count", "runtime_errors"):
        value = item["summary"].get(key, 0 if key == "runtime_errors" else None)
        if not _is_int(value) or value < 0:
            invalid("summary." + key)
    states = {"pass", "fail", "inconclusive", "not_applicable"}
    functional = item["functional"]
    for key in ("responses", "telemetry"):
        if not isinstance(functional.get(key), dict):
            invalid("functional." + key)
    for field, part in (("quality", item["quality"]), ("functional", functional),
                        ("functional.responses", functional["responses"]),
                        ("functional.telemetry", functional["telemetry"])):
        state = part.get("state")
        if not isinstance(state, str) or state not in states:
            invalid(field + ".state")
    responses, telemetry = functional["responses"], functional["telemetry"]
    for field, records, identity in (("functional.responses.results", responses.get("results"), "request_id"),
                                      ("functional.telemetry.sink_records", telemetry.get("sink_records", []), "work_item_id")):
        if (not isinstance(records, list) or any(not isinstance(row, dict) or not _text(row.get(identity)) for row in records)):
            invalid(field)
    expected = telemetry.get("expected_ids")
    if not isinstance(expected, list) or any(not _text(value) for value in expected):
        invalid("functional.telemetry.expected_ids")
    payload_state = telemetry.get("payload_state", "not_applicable")
    if not isinstance(payload_state, str) or payload_state not in states:
        invalid("functional.telemetry.payload_state")
    if "execution" in item and not isinstance(item["execution"], dict):
        invalid("execution")
    requests = item.get("requests", [])
    if not isinstance(requests, list):
        invalid("requests")
    for request in requests:
        if not isinstance(request, dict):
            invalid("requests")
        event_ids = request.get("event_ids", [])
        if not isinstance(event_ids, list) or any(not isinstance(eid, str) for eid in event_ids):
            invalid("requests.event_ids")


def compare_analyses(baseline: dict, candidate: dict, policy: dict | None = None) -> dict:
    """Compare preserved analyses without mixing absolute times across boots."""
    for label, item in (("baseline", baseline), ("candidate", candidate)):
        _validate_comparison_input(label, item)
    resolved = _policy(baseline["policy"], policy)
    compatibility = []

    def check(field: str, b: Any, c: Any, *, require_value: bool = True, valid: bool = True) -> None:
        match = valid and _canonical(b) == _canonical(c)
        if require_value and (b is None or c is None or b == "" or c == ""):
            match = False
        compatibility.append({"field": field, "baseline": deepcopy(b), "candidate": deepcopy(c), "match": bool(match)})

    bm, cm = baseline["manifest"], candidate["manifest"]
    check("engine_version", baseline.get("engine_version"), candidate.get("engine_version"),
          valid=_text(baseline.get("engine_version")) and _text(candidate.get("engine_version")))
    for key in ("workload_id", "response_contract", "instrumentation_version"):
        check(key, bm.get(key), cm.get(key))
    for key in ("os", "version", "architecture", "profile"):
        check("target." + key, bm.get("target", {}).get(key), cm.get("target", {}).get(key))
    for key in ("operation", "budget_ns", "warmup_count"):
        check("policy." + key, baseline["policy"].get(key), candidate["policy"].get(key))
        if resolved[key] != baseline["policy"].get(key):
            check("analysis_policy." + key, baseline["policy"].get(key), resolved[key])
    check("metric_definition", baseline["summary"].get("metric_definition"), candidate["summary"].get("metric_definition"))
    check("request_count", baseline["summary"].get("total_requests"), candidate["summary"].get("total_requests"))
    for key in ("workload_digest", "response_contract_digest", "build_settings", "instrumentation_settings", "request_schedule"):
        if key in bm or key in cm:
            check(key, bm.get(key), cm.get(key))
    source_family = lambda a: "synthetic" if a.get("source_kind") == "synthetic_fixture" else "recorded"
    check("source_family", source_family(baseline), source_family(candidate))
    check("evidence_quality", baseline["quality"].get("state"), candidate["quality"].get("state"),
          valid=baseline["quality"].get("state") == candidate["quality"].get("state") == "pass")
    comparable = all(item["match"] for item in compatibility)
    metrics = {name: _metric_difference(baseline["summary"].get(name), candidate["summary"].get(name))
               for name in ("median_ns", "p95_ns", "max_ns")}
    for name in ("budget_misses", "error_requests", "incomplete_requests", "latency_sample_count"):
        b, c = baseline["summary"].get(name), candidate["summary"].get(name)
        metrics[name] = {"baseline": b, "candidate": c, "delta": c - b if _is_int(b) and _is_int(c) else None}
    br = baseline["functional"].get("responses", {})
    cr = candidate["functional"].get("responses", {})
    bresults = {row["request_id"]: row for row in br.get("results", []) if isinstance(row, dict) and "request_id" in row}
    cresults = {row["request_id"]: row for row in cr.get("results", []) if isinstance(row, dict) and "request_id" in row}
    changed_responses = sorted(rid for rid in set(bresults) | set(cresults)
                               if rid not in bresults or rid not in cresults or
                               _canonical(bresults[rid].get("actual")) != _canonical(cresults[rid].get("actual")) or
                               _canonical(bresults[rid].get("expected")) != _canonical(cresults[rid].get("expected")))
    response_state = _combine_states([br.get("state", "inconclusive"), cr.get("state", "inconclusive")])
    if changed_responses and response_state != "inconclusive":
        response_state = "fail"
    response_check = {"state": response_state, "baseline_state": br.get("state"),
                      "candidate_state": cr.get("state"), "equivalent": not changed_responses and response_state == "pass",
                      "changed_ids": changed_responses}
    bt = baseline["functional"].get("telemetry", {})
    ct = candidate["functional"].get("telemetry", {})
    telemetry_changed = sorted(set(bt.get("expected_ids", [])) ^ set(ct.get("expected_ids", [])))
    telemetry_state = _combine_states([bt.get("state", "inconclusive"), ct.get("state", "inconclusive")])
    if telemetry_changed and telemetry_state != "inconclusive":
        telemetry_state = "fail"
    payload_changed = []
    payload_comparison = "not_applicable"
    if bt.get("payload_state", "not_applicable") != "not_applicable" or ct.get("payload_state", "not_applicable") != "not_applicable":
        bp, cp = bt.get("payload_state", "not_applicable"), ct.get("payload_state", "not_applicable")
        if bp == cp == "pass":
            before_sink = {r["work_item_id"]: r for r in bt.get("sink_records", [])}
            after_sink = {r["work_item_id"]: r for r in ct.get("sink_records", [])}
            payload_changed = sorted(item for item in set(before_sink) | set(after_sink)
                                     if item not in before_sink or item not in after_sink or
                                     _canonical(before_sink[item].get("expected_value")) != _canonical(after_sink[item].get("expected_value")) or
                                     _canonical(before_sink[item].get("actual_value")) != _canonical(after_sink[item].get("actual_value")))
            payload_comparison = "fail" if payload_changed else "pass"
        else:
            payload_comparison = "fail" if "fail" in (bp, cp) else "inconclusive"
        telemetry_state = _combine_states([telemetry_state, payload_comparison])
    telemetry_check = {"state": telemetry_state, "baseline_state": bt.get("state"),
                       "candidate_state": ct.get("state"), "changed_expected_ids": telemetry_changed,
                       "baseline_completed": bt.get("completed"), "candidate_completed": ct.get("completed"),
                       "candidate_outstanding_ids": ct.get("outstanding_ids", []),
                       "candidate_duplicate_ids": ct.get("duplicate_ids", {}),
                       "candidate_failed_ids": ct.get("failed_ids", []), "candidate_rejected_ids": ct.get("rejected_ids", []),
                       "payload_comparison_state": payload_comparison, "changed_payload_ids": payload_changed}
    functional = {"state": _combine_states([response_state, telemetry_state]),
                  "responses": response_check, "telemetry": telemetry_check}
    selected_metric = resolved["comparison_metric"]
    bvalue, cvalue = metrics[selected_metric]["baseline"], metrics[selected_metric]["candidate"]
    tolerance = None
    metric_regression = None
    if bvalue is not None and cvalue is not None:
        bnumber, cnumber = _fraction(bvalue), _fraction(cvalue)
        tolerance = max(Fraction(int(resolved["absolute_tolerance_ns"])), bnumber * _fraction(resolved["relative_tolerance"]))
        metric_regression = cnumber - bnumber > tolerance
    candidate_fail = (candidate["summary"].get("budget_misses", 0) > 0 or
                      candidate["summary"].get("error_requests", 0) > 0 or functional["state"] == "fail")
    candidate_fail = candidate_fail or candidate["summary"].get("runtime_errors", 0) > 0
    if not comparable:
        state = "inconclusive"
    elif candidate_fail or metric_regression:
        state = "fail"
    elif metric_regression is None or functional["state"] == "inconclusive":
        state = "inconclusive"
    else:
        state = "pass"
    comparison_id = "comparison-" + _digest({"baseline": baseline.get("content_digest"),
        "candidate": candidate.get("content_digest"), "policy": resolved, "engine": ENGINE_VERSION})[:24]
    if not comparable:
        observation = "The pair cannot support a timing-improvement verdict because required metadata or evidence quality differs."
    elif state == "fail":
        observation = "The candidate violates a timing or functional check; faster timing alone does not establish a successful fix."
    elif state == "pass":
        observation = "The candidate satisfies the declared timing checks and preserves the recorded response and telemetry identities in this experiment."
    else:
        observation = "The pair lacks sufficient metric samples or correctness evidence for a complete verdict."
    evidence_ids = []
    for analysis in (baseline, candidate):
        for request in analysis.get("requests", [])[:8]:
            evidence_ids.extend(request.get("event_ids", []))
    finding = _finding(comparison_id, "R004", state=state,
        severity="error" if state == "fail" else "warning" if state == "inconclusive" else "info",
        title="Before/after verification", observation=observation,
        next_check="Review compatibility, sample counts, raw events, response values and work-item accounting together.",
        event_ids=evidence_ids, metrics={"comparison_metric": selected_metric, "metric_regression": metric_regression,
            "allowed_delta_ns": _decimal(tolerance, places=None) if tolerance is not None else None,
            "baseline": bvalue, "candidate": cvalue, "functional_state": functional["state"]},
        limitations=["This verdict applies to the recorded workload, not all possible executions.",
                     "Separate boots are valid: only per-run durations, not absolute timestamps, are compared."],
        evidence_class="observed" if comparable else "insufficient_evidence")
    result = {"schema_version": "casebook.comparison.v1", "comparison_id": comparison_id,
              "state": state, "comparable": comparable, "compatibility": compatibility,
              "baseline_run_id": baseline.get("run_id"), "candidate_run_id": candidate.get("run_id"),
              "baseline_analysis_id": baseline.get("analysis_id"), "candidate_analysis_id": candidate.get("analysis_id"),
              "source_kind": baseline.get("source_kind") if source_family(baseline) == source_family(candidate) else "mixed",
              "policy": resolved, "policy_hash": _digest(resolved), "metrics": metrics,
              "functional": functional, "findings": [finding], "limitations": list(LIMITATIONS),
              "execution": {"baseline_state": baseline.get("execution", {}).get("state", "inconclusive"),
                            "candidate_state": candidate.get("execution", {}).get("state", "inconclusive")},
              "timing": {"state": "inconclusive" if not comparable or metric_regression is None else
                         "fail" if metric_regression or candidate["summary"].get("budget_misses", 0) or candidate["summary"].get("error_requests", 0) else "pass",
                         "comparison_metric": selected_metric, "metric_regression": metric_regression,
                         "allowed_delta_ns": _decimal(tolerance, places=None) if tolerance is not None else None,
                         "expression": "candidate - baseline > max(absolute_tolerance_ns, baseline * relative_tolerance)"}}
    result["content_digest"] = _digest(result)
    return result
