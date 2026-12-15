# Engine v2 audit

## Scope and result

This review covered the pure Python analysis and comparison engine, its six
synthetic examples, and hostile input behavior. Each correction below followed
a reproduction against engine v1. The engine version is now
`casebook.engine.v2`; capture, analysis and comparison schema versions remain
unchanged. Analysis IDs consequently distinguish the changed semantics.

The focused verification command was:

```bash
python -m unittest tests.test_engine tests.test_examples tests.test_engine_audit -v
```

It passed **88 tests**, including 19 new audit tests with multiple input
subcases. This is a host engine result. It does not establish a QNX compilation,
target execution, browser check, production benchmark or real-time bound. The
release's combined validation report records the broader test suite separately.

## Reproduced defects and corrections

| Area | Reproduction in v1 | Corrected behavior in v2 |
| --- | --- | --- |
| Exact decimal policy | Baseline 3 ns, candidate 4 ns, zero absolute tolerance and relative tolerance `0.3333333333333333333333333334` produced a false regression after the policy was truncated to 24 decimal places. | Finite decimal strings retain their full mathematical value. The exact allowed delta is `1.0000000000000000000000000002` ns and this comparison passes. |
| Nested interval threshold | A 50% nested interval satisfied an input threshold slightly greater than 50% because the threshold was truncated. | Rule R002 compares the exact fraction against the complete threshold. This case does not emit R002. |
| Unicode and nesting | An escaped unpaired surrogate reached UTF-8 hashing as `UnicodeEncodeError`. A 600-level metadata object passed JSON encoding but exhausted `deepcopy` recursion. | An iterative input walk rejects invalid Unicode, cycles and excessive nesting with `CaptureError` before copying. |
| Displayed issue limit | More than 500 early record issues hid a later `missing_summary`; `drop_count_complete` incorrectly became true. | The engine tracks issue codes independently of the capped displayed list, so the completeness flag remains false. |
| Runtime outcomes | Changing a valid nested send, receive, reply or telemetry completion to `error` could leave both execution and overall state as pass. | Every accepted event's explicit `error` or `timeout` is retained as an execution failure indicator. Telemetry outcome errors also fail its functional check. |
| Capture status | A malformed `run_error` hid `interrupted: true`, or vice versa. A successful manifest status overrode a failed top-level status. | Fields and sources are evaluated independently. A valid failure remains visible alongside malformed evidence. Identical repeated status objects are counted once. |
| Response payloads | An event containing the full correct response object was compared with only `actual.value`, producing a false mismatch. | Only scalar event results use the native response object's `value` shortcut. Structured event results are compared with the complete response value. |
| Independent telemetry evidence | A missing completion in an incomplete capture suppressed a separately observed unexpected enqueue identity. | Missing evidence can remain inconclusive while a separate observed contradiction establishes failure. |
| Comparison inputs | Malformed nested target, metric, response or telemetry values escaped as `AttributeError`, `TypeError` or plain `ValueError`. Analyses with different engine versions could be considered compatible. | Fields consumed by comparison receive explicit shape, scalar and state checks. Malformed inputs raise `CaptureError`; differing engine versions make the pair inconclusive. |

## Preserved behavior and compatibility

The six example captures retain their previous expected summary and quality
states. The baseline/candidate synthetic comparison still passes. Its distinct
boot and clock scopes remain legitimate because the comparison uses durations
computed within each run, never subtraction between boots.

The existing API fields and schemas remain available. Telemetry analysis adds
`event_error_ids` so an explicit outcome failure can be inspected directly.
Capture-status failure records identify their source. Existing analysis IDs and
content digests are not rewritten into v2 identities; reanalysis produces a new
versioned result. Comparisons require both preserved analyses to identify the
same engine version. Reanalyzing both captures under v2 is the way to apply the
corrected behavior to an older pair.

The audit also verifies that changing both expected and actual sink payloads
between runs cannot fabricate preservation. The recorded payloads may agree
within each run and still fail the comparison when the work-item payload
changes between runs. Existing tests continue to cover scalar native response
cross-checks, boolean-versus-integer distinction, duplicate and missing sink
evidence, identity accounting, exact half-nanosecond medians and timestamp
values above JavaScript's safe integer boundary.

## Bounds and arithmetic

Capture and policy inputs now permit at most **128 JSON container levels**.
Container levels count objects and arrays, including the root object. The walk
uses an explicit stack and detects cycles before recursive copying. Comparison
input validation allows eight additional levels for analysis wrappers around
preserved capture payloads; a valid capture payload at the boundary remains
comparable after analysis.

The existing limits of 100,000 events, 256 expected producers, 128 synchronous
span levels, and 500 displayed individual quality issues remain. The final
issue-list entry reports additional issues when the display limit is reached.
Suppressing individual display entries no longer suppresses the completeness
flags that depend on their issue codes.

Timestamp subtraction, medians, budget checks and regression decisions continue
to use integers or exact fractions. Finite decimal policy strings and allowed
delta values are no longer shortened. Display percentages and interval shares
still use the documented truncated decimal display; the engine does not reuse
those display strings to make the verdict. JSON numeric inputs already carry
the precision of their caller's number representation; use decimal strings
when every supplied decimal digit must be preserved.

The input walk is linear in the visited JSON data and keeps a stack bounded by
nesting depth. Existing span construction and iterative lineage traversal
remain bounded by event count and span depth. Sorting and interval-union work
remain dependent on the number of relevant records. This review did not claim
a benchmark for the maximum accepted capture size. Input and derived-file byte
limits are enforced by the storage/import layer; direct Python callers should
also bound the data they provide.

## Remaining limits

The engine evaluates the evidence supplied to it. Provenance labels, expected
responses, ledgers and sink records remain operator assertions, and matching
hashes establish integrity rather than authenticity. The comparison input
checks prevent malformed shapes from crashing the API; they do not authenticate
a fabricated analysis. Portable replay must continue recomputing conclusions
from the original captures.

Without sink records, telemetry verification covers work-item identities, not
payload preservation. Explicit accepted event errors now prevent an all-clear
verdict even if other requests succeed; users must review those observed
outcomes rather than treating good timing as proof of successful execution.
Incomplete evidence alone remains inconclusive. The result does not infer
kernel scheduling states, deadlock, priority inversion, causation, or worst-case
real-time performance.
