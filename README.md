# IPC Casebook for QNX

**Post-hackathon release.** Native evidence was recorded on **16 December 2026**, after the QNX Global Hackathon submission deadline. The submission-era source is commit [`fbf0be7`](https://github.com/MustafaMoin/ipc-casebook-qnx/commit/fbf0be7992c6970cde49e58cb8559002f27b4ef3). [Native evidence](03_QNX_NATIVE_EVIDENCE/QNX_8_X86_64/README.md) · [Complete release package](https://github.com/MustafaMoin/ipc-casebook-qnx/releases/tag/v0.2.0-posthackathon.1)

**Inspect an IPC wait. Verify a change. Replay the evidence.**

IPC Casebook is a working local host application for investigating versioned application instrumentation of QNX message passing. It combines an evidence-linked request timeline, deterministic analysis, guarded before/after comparisons and portable case bundles. It runs without an account, network service, frontend build step or Python runtime dependencies beyond the standard library.

**Release status.** The Windows workflow, Chrome checks and the QNX 8.0.0 x86-64 native suite passed. Open a labeled example for a quick investigation or replay the genuine before/after pair from the delivery. [Release evidence](docs/RELEASE_STATUS.md) · [Native verification procedure](docs/NATIVE_VERIFICATION.md) · [Native results](03_QNX_NATIVE_EVIDENCE/QNX_8_X86_64/README.md)

## Start in under a minute

Install Python **3.10 or newer** if it is not already available. Extract the entire source ZIP and keep its folders together.

**Windows:** double-click `START_WINDOWS.bat`, or open a terminal in this directory:

```powershell
py -3 -m ipc_casebook serve --open
```

**Linux/macOS:**

```sh
python3 -m ipc_casebook serve --open
```

The direct command above uses **http://127.0.0.1:8765**. The supplied Windows/shell launchers choose an available loopback port automatically; use the exact URL printed in their terminal if the browser does not open. QNX is not needed to explore the labeled host examples. Choose **Explore examples → Slow synchronous telemetry**. Select a request or finding, inspect its original evidence, open the candidate example and compare the two runs.

The default data directory is `~/.ipc-casebook`. To keep a self-contained workspace:

```sh
python -m ipc_casebook serve --data-dir ./case-data --port 8765
```

Stop with Ctrl+C. Saved cases remain on disk. The server binds to `127.0.0.1`; it is a local engineering tool, not an Internet deployment server. The release smoke tests exercised the Windows host. See [setup and troubleshooting](docs/HOST_GUIDE.md) for additional launch options.

## What is implemented

| Capability | Result |
| --- | --- |
| Capture import | JSON envelope or an exported case ZIP; exact original JSON bytes are preserved. |
| R001: call budget | A complete successful request exceeds its configured budget only when `duration > budget`. Equality is within budget. |
| R002: nested intervals | Computes the union of correlated synchronous child intervals. Overlap is counted once; this is not exclusive CPU time. |
| R003: evidence quality | Makes incomplete, conflicting, invalid or missing evidence visible. Does not invent an absent return or replace it with zero latency. |
| R004: comparison | Requires compatible workload, target, policy and evidence. Checks timing, response equality and telemetry identities together. |
| Functional checks | Detects wrong responses, missing/duplicate work, rejected/failed work, incomplete draining, record/ledger contradictions and optional sink payload violations. |
| Evidence UI | Requests, selectable spans, finding notes, original-record inspection, manifests, policy revisions and paginated lists. |
| Explanation | Deterministic evidence guide with observation, hypothesis and next check. No external LLM is called. |
| Export/replay | ZIP contains inputs, policies, analyses, reports, digests and comparison context. Replay recomputes findings from the original captures. |
| Native integration source | QNX C sample with actual messaging calls, bounded queue, timeout/error paths and buffered instrumentation. Native build/run is not verified here. |

The visual design uses a warm document canvas, a dark interval timeline, restrained evidence states and readable monospace timing. Tables provide a keyboard-accessible alternative to the timeline. Imported strings are rendered as text. See `docs/UI_REVIEW.md` for implemented interactions and outstanding browser checks.

## Six included synthetic cases

These are generated fixtures used to validate the host application. Their numbers are **not measurements from QNX**.

| Example ID | Purpose | Expected result |
| --- | --- | --- |
| `healthy` | Complete request path within the budget | Pass |
| `baseline` | Synchronous telemetry keeps the caller waiting | Budget failure and nested interval findings |
| `candidate` | Deferred telemetry completes the same expected work | Pass; comparable to baseline |
| `incomplete` | A return and summary are missing | Inconclusive evidence |
| `mismatch` | Workload differs | Comparison is inconclusive |
| `dropped-work` | Fast responses hide lost/duplicate work | Functional failure |

The small fixture pair has a 44 ms baseline median and a 4 ms candidate median. These are deliberate fixture inputs, useful for checking calculations and UI behavior. Each has only three request samples, so p95 is unavailable. The engine requires at least 100 successful measured samples before reporting its nearest-rank p95.

## Command-line workflow

Use `python` or your platform's equivalent (`py -3` / `python3`). No package installation is required when running from this directory.

```sh
python -m ipc_casebook doctor
python -m ipc_casebook examples
python -m ipc_casebook examples baseline --out baseline.json
python -m ipc_casebook analyze baseline.json --out analysis.json --report report.html
python -m ipc_casebook import baseline.json --data-dir ./case-data
python -m ipc_casebook examples candidate --out candidate.json
python -m ipc_casebook import candidate.json --data-dir ./case-data
python -m ipc_casebook compare synthetic-baseline synthetic-candidate --data-dir ./case-data --out comparison.json
python -m ipc_casebook export synthetic-baseline --data-dir ./case-data --out case.zip
python -m ipc_casebook replay case.zip --data-dir ./fresh-replay
```

For a bundle containing both runs and the comparison, add the actual `comparison_id` from the comparison result to the export command using `--comparison-id`. The UI handles this selection directly through its **Include the current comparison** checkbox.

By default, CLI exit code 0 means the command completed, even when an analyzed capture correctly has a `fail` verdict; input/storage errors return 2. Add `--fail-on-verdict` to `analyze` or `compare` for an automation gate: 0 pass, 3 fail, 4 inconclusive or unknown. Output evidence is retained before the verdict exit. See [AUTOMATION.md](docs/AUTOMATION.md) for CI and concurrent local use.

## Native QNX route

Follow **`docs/QNX_SETUP.md`** to initialize an authorized QNX SDP 8.0 environment, build the native sample, run baseline and async modes on the target, copy the output and package it with `scripts/package_capture.py`.

This release's native fixture uses **one process with separate client, controller, telemetry and optional worker threads**. Communication uses private QNX channels and native `MsgSend`, `MsgReceive`, `MsgReply` and `TimerTimeout`. It does not demonstrate process isolation. The async variant acknowledges admission, handles queue overflow explicitly and accounts for every admitted item during draining. Sender acknowledgements and sink effects are recorded separately.

The SDK, target image and license are not included. The development environment had neither `qcc` nor QNX QEMU. Host tests and source review do not substitute for a native build, target run or hardware timing experiment.

## Validation

```sh
python -m unittest discover -s tests -v
python scripts/validate_release.py
```

The second command writes the actual test log, machine-readable results and environment details to `evidence/`. Native execution and rendered browser checks are separate statuses; they are not silently counted as passed host tests.

The optional `scripts/browser_smoke.py` runs UI tests when Playwright and a real supported browser are installed. Its installation/use instructions and the manual keyboard, zoom and responsive checks are in `docs/UI_REVIEW.md`. See the [Windows browser report](evidence/BROWSER_WINDOWS.json) for the executed checks.

## Project layout

```text
ipc_casebook/          Deterministic engine, storage, local API, CLI and reports
ipc_casebook/static/   Plain HTML, CSS and JavaScript application
qnx-sample/            Native QNX sample and portable queue component
scripts/              Capture packager, environment doctor and validation tools
tests/                Meaningful automated host tests
docs/                 Architecture, data/API contract, QNX setup, UI review and demo
evidence/             Actual host validation records and labeled example evidence
```

Read the [architecture](docs/ARCHITECTURE.md), [capture and API specification](docs/API_AND_DATA.md), [codelab](docs/CODELAB.md), [security notes](docs/SECURITY.md) and [release notes](docs/RELEASE_NOTES.md).

## Limits of this release

The importer supports the supplied versioned application-capture contract. It does not parse arbitrary QNX `.kev` kernel traces or arbitrary third-party logs. App-call elapsed time can include waiting and scheduling; it does not establish exact kernel wait-state durations, deadlock, priority inversion or worst-case real-time guarantees.

Input provenance is declared by the source. SHA-256 checks detect changed bytes; they do not authenticate the target. The core does not send telemetry, call external AI, execute imported code or repair production software. Multi-user hosting, remote agents, kernel adapters, process-isolation experiments and production certification are outside this release.

Source code is supplied under the MIT license in `LICENSE`. Runtime uses only the Python standard library and browser APIs. No third-party UI assets, hosted fonts or QNX redistributables are bundled. This independent developer project does not claim QNX endorsement.

## What changed in 0.2.0

The hardened release uses engine v2, preserves exact decimal policy thresholds, aggregates independent failure evidence, and bounds malformed inputs. It adds process-safe local storage, explicit CLI verdict gates, UI comparison/focus fixes and a recorded native verification workflow. The full change record is in [CHANGELOG.md](docs/CHANGELOG.md).

Actual host results are in `evidence/VALIDATION.json`; native QNX and browser execution remain separate gates in [RELEASE_STATUS.md](docs/RELEASE_STATUS.md). The [Host validation workflow](.github/workflows/host-validation.yml) publishes test artifacts by platform and Python version. See the [live Actions results](https://github.com/MustafaMoin/ipc-casebook-qnx/actions).
