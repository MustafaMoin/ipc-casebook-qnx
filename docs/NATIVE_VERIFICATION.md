# Native build, collection and verification

## Current status and remaining dependency

**The native executable has not been compiled or run on QNX in this development environment.** `qcc`, an initialized QNX SDP environment and a running QNX target are absent. The portable queue/signal tests and verifier tests run on the host. They do not exercise QNX messaging or establish ABI compatibility.

The remaining dependency is concrete: an operator must use an authorized QNX SDP 8 installation and a booted QNX 8 target of the matching architecture. Obtain and initialize those through the official [QNX Everywhere](https://qnx.software/en/developers/get-started/qnx-everywhere) and [QNX 8 Quick Start](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.quickstart/topic/about.html) workflow. This project supplies no SDK, license, target image, account credentials or installation bypass.

Once that environment exists, the supplied workflow records the build, runs six target scenarios, packages the original application records, analyzes them and writes reviewable reports. It requires no Python on the target. The host uses Python 3.10 or later; the target uses the standard shell and basic utilities invoked by `run_verification.sh`.

## 1. Record the compiler invocation on the SDK host

Open the SDK-initialized command environment and run from the project root:

```sh
python scripts/qnx_doctor.py --require-sdk
```

Inspect `qcc_targets`. Choose the matching installed C target. For an x86-64 target:

```sh
python scripts/qnx_doctor.py --record-build ./qnx-build --target gcc_ntox86_64
```

For AArch64, substitute `gcc_ntoaarch64le` when listed locally. QNX documents `qcc -V` for available targets and `--version` for the compiler/default toolchain. The recorded command uses C11, warnings as errors, optimization and debug information. Native commands omit `-pthread`, which QNX documents as unnecessary. [Official qcc reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/q/qcc.html).

`qnx-build` must be new. The recorder saves:

| File | Purpose |
| --- | --- |
| `build.json` | Actual compiler inventory, command, return code, duration, target, source hashes and binary digest. |
| `compiler.log` | Complete combined command output, including failures. |
| `source/` | A snapshot of this project's four native source/header files. No SDK files are copied. |
| `source_revision.txt` | A reproducible identifier derived from the source bytes. Target runs use this exact identifier. |
| `casebook_demo` | The application executable, present only when the compiler creates it. |
| `run_verification.sh` | The exact target runner from this project. |

An absent compiler or unlisted target produces `NOT_RUN` and exit code 2. A compiler error, missing output or 60-second invocation timeout produces a failure record and exit code 2. Inspect the diagnostics, resolve the environment/build issue and use a fresh output directory. Earlier evidence is never replaced. `RECORDED` means the observed compiler invocation returned zero and produced bytes; it does not authenticate that compiler or establish target execution.

## 2. Collect on the QNX target

Deploy the complete recorded build directory through your authorized transfer/debug workflow. Preserve executable permission on `casebook_demo`. Run the deployed script on the target:

```sh
sh /absolute/deployed/qnx-build/run_verification.sh /absolute/deployed/qnx-build ./capture-suite session01
```

Replace the deployed directory and session ID. The output parent must be new. Session IDs accept ASCII letters, digits, dots, underscores and hyphens, with a maximum of 40 characters. Use a new ID after reboot or when moving to another machine. This operator-assigned ID is not a measured boot identifier.

The runner requires `uname` to declare QNX 8.x and refuses host execution. It copies the application to `capture-suite/executed_casebook_demo` and executes that preserved copy. It saves the build record, compiler log, runner, source identifier, target `uname` outputs, target timestamps, each argument vector, standard output/error, process exit status and signal/watchdog information.

All six scenarios use the same executable:

| Scenario | Configured workload | Required captured outcome |
| --- | --- | --- |
| `baseline` | Synchronous; 64 requests; 20 ms sink work; 1000 ms send timeout. | Correct responses and sink records; over-budget control calls with nested IPC evidence. |
| `async` | Deferred; 64 requests; queue 64; the same work and send timeout. | Correct responses, all admitted work completed, matching sink payloads, and a passing recorded comparison. |
| `queue-full` | Deferred; 64 requests; queue 1; 500 ms work; 2000 ms timeout. | Explicit rejected requests; admitted work still completes and drains. |
| `timeout` | Deferred; 8 requests; queue 8; 200 ms work; 10 ms timeout. | Recorded telemetry send timeouts and failed work identities. |
| `drain-expiry` | Deferred; 32 requests; queue 32; 100 ms work; 1 ms drain budget. | Explicit drain expiry and failed work; no omitted admitted item. |
| `interrupt` | Deferred; 64 requests; queue 64; 100 ms work. | SIGTERM is sent after one second; the application records the signal and accounts for accepted work during shutdown. |

These are **configured inputs and expected checks**, not measurements already obtained. Scheduler and VM behavior can prevent a particular negative condition from occurring. The verifier then fails that scenario; it does not accept an unrelated failure as the expected result. Preserve the capture and investigate before changing the scenario profile or making a claim.

Each case has an outer watchdog: after 30 seconds it records expiry and requests termination, then sends SIGKILL after a further five seconds if necessary. A watchdog result never passes verification. This diagnostic bound is not a hard real-time guarantee. Startup failures, abrupt process death and interrupted suite collection remain failures with partial logs preserved.

The runner continues through all six cases. Each positive application run must exit 0; each intentional negative run must exit 1. Exit 2, signal death, a missing manifest or watchdog expiry marks collection unsuccessful. Process status alone is insufficient: the host checks the actual captured cause and accounting.

## 3. Verify and package on the host

Copy the entire `capture-suite` directory back without editing files. From the same source release used for compilation:

```sh
python scripts/verify_qnx_capture.py ./capture-suite --output ./native-review
```

The output directory must be new. Verification never executes the copied binary or evaluates logged command text. It checks source/build/runner linkage, binary digest and ELF architecture, target/session identities, exact scenario settings and argument vectors, the original 10 ms policy, data quality, responses, work ledgers, sink payloads and the expected failure cause. Missing summaries or terminal work records fail negative cases too.

The verifier uses the browser/CLI's core analyzer. It preserves the baseline's timing problem and recomputes the positive comparison. A faster candidate with a response mismatch, lost work, invalid data, runtime error or budget violation cannot pass. Every selected input is recorded with a byte count and SHA-256 digest.

| Output | Use |
| --- | --- |
| `NATIVE_VERIFICATION.json` | Overall **record-check** verdict, individual checks, scenarios, input/output digests and provenance limitations. |
| Six `*.capture.json` files | Importable captures retaining source records and file digests. |
| Six `*.analysis.json` files | Complete deterministic analyses. |
| Six `*.report.html` files | Standalone reports; the async report includes the actual comparison. |
| `comparison.json` | Recomputed compatibility, timing and functional comparison of the positive pair. |

Exit 0 means every supplied-record check passed. Exit 3 means a check failed; inspect the generated report and retained captures. Exit 2 is a command/output-path error. Missing input files can reduce the artifact count; they never become fabricated records.

**`native_build_verified` and `target_execution_verified` remain false even when all record checks pass.** The report verifies consistency and outcomes in supplied records. It does not authenticate the machine or compiler. Unit tests supply internally consistent invented records to prove those flags never become true merely because filenames, `uname`, hashes and statuses agree. Separately review the actual SDK environment, target session and reproduction evidence before asserting native execution. Preserve that operator review alongside the machine-readable results; do not edit raw captures or reports to imply attestation.

## Evidence to retain

Keep the original `qnx-build`, complete target `capture-suite`, host `native-review`, exact source release and a short operator note identifying the host/target and session. Include actual compilation, target execution and replay recordings/screenshots if the submission requires them. Those are operator evidence; a hash provides integrity, not a signature.

Import the positive captures into the browser, inspect quality and the response/work-item tables, then compare baseline with async. Open the four negative captures to demonstrate that rejection, timeout, expiry and interruption remain visible failures. Export and replay the positive comparison through the application's normal evidence-bundle controls.

Host checks for the supporting implementation are:

```sh
python -m unittest tests.test_capture_package tests.test_native_verification -v
make -C qnx-sample host-test
```

The C test covers the portable bounded queue, concurrent FIFO/admission, admission logging before publication, close/drain wakeup and real host signal-to-thread atomic visibility. It does not compile `casebook_demo.c`. Repeated target trials, instrumentation-overhead measurements, actual native compilation and kernel behavior remain target work after this procedure is run.
