"""Small, explicitly synthetic demonstrations for offline host validation.

These are generated fixtures, never captured QNX measurements. Origin markers
remain in the manifest and every event. Callers receive independent objects.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy

from .engine import DEFAULT_POLICY


_CATALOG = (
    {"id": "healthy", "title": "Healthy request path", "description": "Synthetic control requests stay inside the declared budget, with complete response and telemetry evidence."},
    {"id": "baseline", "title": "Slow synchronous telemetry", "description": "Synthetic baseline: a controller waits for telemetry before replying. Inspect a budget breach and its nested call evidence."},
    {"id": "candidate", "title": "Deferred telemetry candidate", "description": "Synthetic candidate: responses finish earlier while the same work-item identities complete outside the response path."},
    {"id": "incomplete", "title": "Incomplete recording", "description": "Synthetic negative case: a missing return and producer summary must prevent an all-clear verdict."},
    {"id": "mismatch", "title": "Different workload", "description": "Synthetic comparison guard: the workload differs, so this run cannot substantiate an improvement over the baseline."},
    {"id": "dropped-work", "title": "Fast but incorrect change", "description": "Synthetic negative case: timing improves but a telemetry item is lost and another completes twice."},
)


def list_examples() -> list[dict]:
    return deepcopy(list(_CATALOG))


def _build(mode: str, example_id: str) -> dict:
    run_id = "synthetic-" + example_id
    session = "fixture-session-" + example_id
    clock = session + ":CLOCK_MONOTONIC"
    asynchronous = mode == "candidate"
    producers = ["client", "controller", "telemetry"] + (["worker"] if asynchronous else [])
    names = {"client": "request-client", "controller": "controller-service",
             "telemetry": "telemetry-service", "worker": "telemetry-worker"}
    pid = {name: 100 + index for index, name in enumerate(producers)}
    # Deliberately exceeds the JavaScript safe-integer boundary. The exact
    # string is the evidence value; charting can use relative BigInt values.
    origin = 9_007_199_254_740_993
    records: list[dict] = []

    def emit(producer: str, offset: int, event_type: str, *, request_id=None,
             span_id=None, parent_span_id=None, linked_request_id=None,
             work_item_id=None, operation=None, status=None, attributes=None,
             result=None) -> None:
        records.append({
            "schema_version": "casebook.capture.v1", "event_id": "pending",
            "run_id": run_id, "target_session_id": session, "clock_domain_id": clock,
            "producer_id": producer, "sequence": 0, "ts_ns": str(origin + offset),
            "event_type": event_type, "process_instance_id": run_id + ":" + producer,
            "pid": pid[producer], "tid": 1, "process_name": names[producer],
            "request_id": request_id, "span_id": span_id, "parent_span_id": parent_span_id,
            "work_item_id": work_item_id, "linked_request_id": linked_request_id,
            "operation": operation, "status": status, "error_code": None,
            "result": result, "attributes": {"synthetic": True, **(attributes or {})},
        })

    emit("client", 0, "run.start", attributes={"scenario": mode})
    if mode == "baseline":
        durations = [44_000_000, 39_000_000, 47_000_000]
    elif mode == "candidate":
        durations = [4_000_000, 3_500_000, 4_500_000]
    else:
        durations = [2_100_000, 2_500_000, 2_200_000]
    responses = []
    item_ids = []
    for index, duration in enumerate(durations, 1):
        request_id, item = f"req{index:03}", f"item{index:03}"
        root, child = request_id + ".client", request_id + ".telemetry"
        start = 1_000_000 + (index - 1) * 100_000_000
        expected = index * 7 + 3
        item_ids.append(item)
        root_context = {"request_id": request_id, "span_id": root, "operation": "control.request"}
        emit("client", start, "ipc.send.enter", **root_context)
        emit("controller", start + 100_000, "ipc.receive.return", status="ok", **root_context)
        if asynchronous:
            emit("controller", start + 200_000, "telemetry.enqueue", request_id=request_id,
                 work_item_id=item, linked_request_id=request_id, status="ok")
            child_start, child_end = start + 5_000_000, start + 43_000_000
            child_context = {"request_id": request_id, "span_id": child, "parent_span_id": None,
                             "linked_request_id": request_id, "work_item_id": item,
                             "operation": "telemetry.write"}
            emit("worker", child_start - 10_000, "telemetry.dequeue", request_id=request_id,
                 work_item_id=item, linked_request_id=request_id, status="ok")
            emit("worker", child_start, "ipc.send.enter", **child_context)
            emit("telemetry", child_start + 50_000, "ipc.receive.return", status="ok", **child_context)
            emit("telemetry", child_end - 100_000, "telemetry.complete", request_id=request_id,
                 work_item_id=item, linked_request_id=request_id, status="ok")
            emit("telemetry", child_end - 50_000, "ipc.reply.enter", status="ok", **child_context)
            emit("worker", child_end, "ipc.send.return", status="ok", **child_context)
            # Reply-return logging can occur after send-return on another CPU.
            emit("telemetry", child_end + 50_000, "ipc.reply.return", status="ok", **child_context)
        else:
            child_start = start + 200_000
            child_end = start + duration - 300_000
            child_context = {"request_id": request_id, "span_id": child, "parent_span_id": root,
                             "operation": "telemetry.write", "work_item_id": item}
            emit("controller", child_start - 10_000, "telemetry.enqueue", request_id=request_id,
                 work_item_id=item, status="ok")
            emit("controller", child_start, "ipc.send.enter", **child_context)
            emit("telemetry", child_start + 50_000, "ipc.receive.return", status="ok", **child_context)
            emit("telemetry", child_end - 100_000, "telemetry.complete", request_id=request_id,
                 work_item_id=item, status="ok")
            emit("telemetry", child_end - 50_000, "ipc.reply.enter", status="ok", **child_context)
            emit("controller", child_end, "ipc.send.return", status="ok", **child_context)
            emit("telemetry", child_end + 50_000, "ipc.reply.return", status="ok", **child_context)
        emit("controller", start + duration - 100_000, "ipc.reply.enter", status="ok", result=expected, **root_context)
        emit("client", start + duration, "ipc.send.return", status="ok", result=expected, **root_context)
        emit("controller", start + duration + 50_000, "ipc.reply.return", status="ok", **root_context)
        responses.append({"request_id": request_id, "expected": expected, "actual": expected, "status": "ok"})
    last_offset = max(int(record["ts_ns"]) - origin for record in records) + 10_000
    emit("client", last_offset, "run.end", attributes={"request_count": len(durations)})
    counts = Counter(record["producer_id"] for record in records)
    for index, producer in enumerate(producers, 1):
        emit(producer, last_offset + index * 1_000, "capture.summary", attributes={
            "recorded_events": counts[producer], "dropped_events": 0, "flush_complete": True})
    records.sort(key=lambda e: (int(e["ts_ns"]), e["producer_id"], e["event_type"]))
    sequence = Counter()
    for record in records:
        producer = record["producer_id"]
        record["sequence"] = sequence[producer]
        record["event_id"] = f"{run_id}:{producer}:{sequence[producer]:04}"
        sequence[producer] += 1
    return {
        "manifest": {
            "schema_version": "casebook.manifest.v1", "run_id": run_id,
            "label": next(row["title"] for row in _CATALOG if row["id"] == example_id),
            "source_kind": "synthetic_fixture", "synthetic": True, "fixture_id": example_id,
            "target_session_id": session, "clock_domain_id": clock,
            "target_session_method": "Synthetic fixture namespace; no target was booted.",
            "target": {"os": "QNX", "version": "8.0 (fixture target only)",
                       "architecture": "x86_64", "profile": "synthetic-ipc-lab-v1"},
            "workload_id": "three-deterministic-control-requests-v1",
            "response_contract": "response = input_index * 7 + 3; telemetry completion is separately verified",
            "instrumentation_version": "casebook.capture.v1", "expected_producers": producers,
            "request_count": len(durations), "source_revision": "synthetic-" + mode + "-v1",
            "provenance_note": "Generated synthetic example for host-software validation and UI exploration. No QNX build, target execution, or measured benchmark is claimed.",
            "qnx_build_verified": False, "target_execution_verified": False,
        },
        "events": records, "responses": responses,
        "telemetry": {"expected_ids": item_ids, "accepted_ids": list(item_ids),
                      "completed_ids": list(item_ids), "failed_ids": [], "rejected_ids": [],
                      "drain_complete": True, "queue_capacity": 8,
                      "overflow_policy": "reject_and_fail_scenario"},
        "policy": deepcopy(DEFAULT_POLICY),
    }


def get_example(example_id: str) -> dict:
    """Return a fresh capture; unknown names raise KeyError, never read paths."""
    if example_id == "dropped_work":
        example_id = "dropped-work"
    if example_id not in {entry["id"] for entry in _CATALOG}:
        raise KeyError(example_id)
    mode = "baseline" if example_id == "baseline" else "healthy" if example_id in {"healthy", "incomplete"} else "candidate"
    capture = _build(mode, example_id)
    if example_id == "incomplete":
        capture["events"] = [e for e in capture["events"] if not (
            e["event_type"] == "ipc.send.return" and e["span_id"] == "req002.client") and not (
            e["event_type"] == "capture.summary" and e["producer_id"] == "telemetry")]
        capture["manifest"]["provenance_note"] += " The fixture intentionally omits a return and a producer summary."
    elif example_id == "mismatch":
        capture["manifest"]["workload_id"] = "different-unmatched-workload-v2"
        capture["manifest"]["provenance_note"] += " Its workload metadata intentionally differs from the baseline."
    elif example_id == "dropped-work":
        # Same aggregate count, but one work item was lost and another repeated.
        capture["telemetry"]["completed_ids"] = ["item001", "item001", "item003"]
        capture["telemetry"]["drain_complete"] = False
        capture["events"] = [e for e in capture["events"] if not (
            e["event_type"] == "telemetry.complete" and e["work_item_id"] == "item002")]
        # Capture completeness is intact; the declared operation itself lost
        # work. Recount after deliberately changing the synthetic scenario.
        counts = Counter(e["producer_id"] for e in capture["events"] if e["event_type"] != "capture.summary")
        for e in capture["events"]:
            if e["event_type"] == "capture.summary":
                e["attributes"]["recorded_events"] = counts[e["producer_id"]]
        sequence = Counter()
        for e in capture["events"]:
            producer = e["producer_id"]
            e["sequence"] = sequence[producer]
            e["event_id"] = f"{e['run_id']}:{producer}:{sequence[producer]:04}"
            sequence[producer] += 1
        capture["manifest"]["provenance_note"] += " Work-item identity accounting intentionally fails despite faster responses."
    return capture
