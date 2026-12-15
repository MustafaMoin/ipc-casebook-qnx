# Release changes

## Windows release verification

- Verified the application in Chrome on Windows and reviewed screenshots at desktop, tablet and phone widths. Verified evidence inspection, a report download and an inconclusive comparison at Chrome's built-in 200% zoom.
- Added a keyboard-accessible link from findings to the evidence note. Long labels fit the phone view and remain available in the manifest.
- Matched incomplete timeline labels to accessible names, exposed named scroll regions for the timeline and JSON previews, and verified contrast in the live Chrome interface.
- Preserved Unix line endings for QNX scripts transferred from Windows.
- Kept the portable queue's signal-to-thread test active on MinGW and added a `--no-open` launcher option for repeatable host checks.
- Kept unusually compressible original evidence exportable and replayable within the existing ZIP limits.
- Kept analysis storage and atomic writes working in deep Windows release paths.
- Returned the same session error for invalid ASCII and non-ASCII credentials.

## 0.2.0 — engine `casebook.engine.v2`

This revision hardens the completed host workflow and adds a repeatable native verification handoff. It does not promote synthetic or portable-host tests into QNX execution evidence.

### Analysis correctness

- Exact decimal policy thresholds retain all accepted digits, including comparisons beyond 24 decimal places.
- Explicit error/timeout outcomes on accepted IPC and telemetry records contribute to execution failure. Independent manifest/envelope error information cannot be hidden by a successful or malformed sibling field.
- Structured response values are compared as structures; only scalar event results use the documented `actual.value` correspondence.
- Incomplete telemetry in one stage cannot suppress an independently observed contradiction in another.
- Quality issue display limits no longer change completeness calculations. JSON nesting, malformed Unicode and invalid comparison structures return controlled outcomes.
- Comparisons require compatible engine versions. Replaying a v1 bundle preserves its original inputs but computes a new v2 analysis; old and new analysis IDs or verdicts can differ. See `ENGINE_AUDIT.md`.

### Storage and automation

- CLI and server processes coordinate local mutations with a shared OS lock. Concurrent analysis revisions remain addressable, and each reanalysis returns its own revision.
- Temporary files have unique names and restrictive creation permissions. Original bytes remain immutable and verified.
- Derived evidence receives sufficient nesting headroom to retain a valid input payload through store, report, export and replay.
- `analyze` and `compare` support `--fail-on-verdict`; outputs remain available on failed/inconclusive gates.
- Launchers choose an available loopback port and show an actionable Python version/setup message.
- GitHub workflow source covers a host platform matrix and actual browser checks. Current execution reports are linked in [Release status](RELEASE_STATUS.md).
- `check_source_package.py` verifies the final archive inventory/hashes and exercises its cleanly extracted source without site-packages.

### Interface

- Failed case selection restores the displayed selector. Editing comparison inputs or replacing an analysis invalidates stale requests/results.
- Saved comparison selectors, policy and analysis revisions stay aligned.
- Pagination preserves keyboard focus; scroll regions are named and focusable; invalid tolerance controls receive actionable focus.
- Unverified interval endpoints do not become complete solid spans. Linked background semantics remain distinct from synchronous child intervals.
- Focused DOM logic tests use the shipped JavaScript with actual engine fixtures. They are not a rendered-browser review. See `UI_REVIEW.md`.

### Native source and evidence handoff

- Stop state shared among threads uses lock-free C atomics; signal identity is retained separately.
- Interrupt/error shutdown skips sends to canceled receivers, and fixture waits observe stop state.
- Portable tests exercise concurrent queue admission, ordering, close wakeups and signal visibility.
- SDK inventory can record an actual selected `qcc` build with its source/log/binary digests. A target-only batch runner and host verifier preserve scenario outcomes and provenance limitations. See `NATIVE_VERIFICATION.md`.

### Still requiring external execution or account access

Actual QNX compilation, execution and instrumentation overhead, manual assistive-technology review, and the owner-controlled video and entry. Future multi-user collaboration, arbitrary trace adapters and demand/adoption studies remain outside the bounded host release.

## 0.1.0

Initial host implementation: six synthetic cases; exact event analysis; evidence navigation; guarded comparison; local CLI/API; immutable capture storage; reports and portable replay; native QNX integration source; codelab and demo/submission draft.
