# QNX integration and capture setup

## Verification status

**Native build and execution: UNVERIFIED.** This development environment has no `qcc`, initialized QNX SDP environment or running QNX target. The source has received an independent API/concurrency review and the portable components have host tests. Actual SDK compilation and target execution remain required; host checks do not establish QNX compatibility.

The host application can analyze and replay its labeled synthetic examples without installing QNX. That is the immediate usable route. Do not relabel those examples as native captures.

## Windows host with an x86-64 VMware or VirtualBox target

1. Sign in through [QNX Everywhere](https://www.qnx.com/products/everywhere/) and accept and deploy your non-commercial SDP 8.0 license using myQNX License Manager.
2. Download the Windows installer from the [QNX Software Center](https://www.qnx.com/download/group.html?programid=29178). Use the official [installation guide](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.quickstart/topic/install_host.html) to install SDP 8.0. Choose a drive with sufficient free space for the SDK and target image. In a Windows command prompt, run the SDK's `qnxsdp-env.bat`.
3. Use the [QNX VMware quickstart](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.quickstart/topic/create_target_system.html), or generate the VM with `mkqnximage --type=vmware --arch=x86_64 --run` from a new VM directory. QNX also supports an x86-64 VirtualBox target on Windows. Set up its virtual network and DHCP first, then use `--type=vbox`. Keep the development network private. [QNX VM platform and networking reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html)
4. Find the VM address with `mkqnximage --getip` and confirm SSH connectivity and `uname -srm`. On the host, run `python scripts/qnx_doctor.py --require-sdk`, inspect the compiler target list, and follow the recorded verification procedure below. Transfer the binary and LF shell scripts without text conversion.

For QEMU, use the supported Ubuntu 22.04 or 24.04 host route. [QNX Quick Start Target Image for QEMU](https://qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.target_images/topic/qsti_qemu/about.html)

## Deliberate implementation scope

`qnx-sample/casebook_demo.c` uses actual QNX `ChannelCreate`, `ConnectAttach`, `MsgSend`, `MsgReceive` and `MsgReply` calls. One process contains client, controller and telemetry role threads, each with separate producer identity; asynchronous mode adds a worker. Private channels support same-process communication without requiring public-channel abilities. This release does **not** demonstrate process isolation or three independent processes. The smaller fixture avoids unrelated process supervision and public-channel setup while preserving native synchronous messaging.

The synchronous variant waits for a deliberately delayed telemetry response before replying to a control request. The asynchronous variant admits telemetry to a fixed-capacity queue and replies after admission. Its worker performs the same native telemetry call. Both response contracts are `value = 2 * request + 1`, with telemetry admission acknowledged. A full queue rejects the new item explicitly and marks that request as an error; it does not silently drop work or advertise successful equivalence.

Every accepted item must be accounted for by identity. The sink records payload values and delivery counts separately from sender acknowledgements: a timed-out sender does not prove the sink did no work. The analyzer's generic identity checks should be reviewed alongside these `sink_records` before claiming payload preservation.

## Preferred recorded build and verification workflow

The full procedure is in [NATIVE_VERIFICATION.md](NATIVE_VERIFICATION.md). It records a real build, runs six native scenarios, verifies the actual recorded outcomes and writes importable captures, analyses and HTML reports. No Python is needed on the target.

On the SDK-initialized host, choose an installed target and record the build:

```sh
python scripts/qnx_doctor.py --require-sdk
python scripts/qnx_doctor.py --record-build ./qnx-build --target gcc_ntox86_64
```

Deploy the complete recorded build directory to the matching QNX 8 target, preserving executable permission. Run on the target:

```sh
sh /absolute/deployed/qnx-build/run_verification.sh /absolute/deployed/qnx-build ./capture-suite session01
```

Copy the complete suite back without editing files, then run on the host using the same source release:

```sh
python scripts/verify_qnx_capture.py ./capture-suite --output ./native-review
```

The target suite covers the positive pair, queue-full rejection, telemetry timeout, drain expiry and SIGTERM. It saves actual commands, exit statuses, build/binary linkage, target metadata and logs. The host verifies the recorded causes and complete work accounting, including negative cases. Missing summaries, unrelated failures, weakened policy, changed binary bytes or absent signal evidence cannot pass. All output directories must be fresh.

A passing report establishes consistency and expected outcomes in the supplied records. Its `native_build_verified` and `target_execution_verified` flags stay false: operator-supplied files, hashes and `uname` output do not authenticate a compiler or machine. Preserve a separate review of actual compilation, target execution and replay before claiming native validation.

## Prepare the SDK and manual build alternative

Use your authorized [QNX Everywhere access](https://qnx.software/en/developers/get-started/qnx-everywhere) and the [QNX 8 Quick Start](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.quickstart/topic/about.html). Install the appropriate SDP and target image through the documented process. No SDK, license or system image is distributed here.

After the SDK's environment is initialized, run on the host:

```sh
python scripts/qnx_doctor.py
qcc --version
qcc -V
```

The doctor reports SDK discovery and available target names without claiming a successful native build. Save the actual compiler version and target listing with your reproduction evidence. Officially documented target names include `gcc_ntox86_64` and `gcc_ntoaarch64le`; select one only after it appears in your installation and matches your target. [QNX qcc reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/q/qcc.html).

From a POSIX shell with make, an x86-64 build command is:

```sh
make -C qnx-sample TARGET=gcc_ntox86_64
```

The Makefile invokes the installed `qcc`. On Windows, use the official SDK-initialized command environment or Toolkit workflow; do not assume a Linux SDK can compile in an unconfigured Windows shell. An equivalent direct compiler invocation, after selecting an installed target, is:

```text
qcc -Vgcc_ntox86_64 -std=c11 -D_QNX_SOURCE=1 -Wall -Wextra -O2 -g qnx-sample/casebook_demo.c qnx-sample/queue.c -o casebook_demo
```

These are the supplied build instructions, **not commands verified with QNX in this environment**. Preserve actual compilation errors and correct them before claiming compatibility. `-pthread` is not used in the native command because QNX documents it as unnecessary. The separate host queue test needs the host compiler's thread option.

## Manual positive-pair alternative

Deploy the compiled executable and `run_pair.sh` using your configured QNX development workflow. Supply a fresh session ID, the actual source revision and a new output directory. The session ID scopes this experiment; it is not automatically a cryptographically verified boot identifier. Use one ID for this pair on the same target session, and change it after reboot or when moving to another target.

On the target, from the directory containing the files:

```sh
sh run_pair.sh /absolute/path/to/casebook_demo ./capture-pair session01 ACTUAL_REVISION
```

Replace the absolute executable path and `ACTUAL_REVISION`. The default experiment makes 64 sequential control calls and gives the telemetry sink 20 ms of deliberate work per item. These are workload settings, not measured results. The output parent must not already exist. The script stops if either run exits with an error, preserving the failed capture for inspection.

For a manual run:

```sh
./casebook_demo --mode async --out ./capture-async --run-id run-async --session-id session01 --source-revision ACTUAL_REVISION --requests 64 --queue-capacity 64 --delay-ms 20 --timeout-ms 1000 --drain-ms 10000
```

Arguments are bounded to 1–1024 requests per run, keeping this producer's verbose JSON comfortably within the host's 50 MiB import limit. Use several complete runs for larger experiments. Run/session/revision identifiers accept letters, digits, dots, underscores and hyphens, up to 60 characters; `.` and `..` are rejected. The full-suite runner limits session IDs to 40 characters to leave room for scenario suffixes. Try a smaller queue only as an explicitly named negative case. A queue-full error is expected evidence of the configured rejection policy, not a successful optimization.

`run_pair.sh` remains a manual two-case helper. It does not record the complete build-linked six-case suite; use `run_verification.sh` for that procedure.

### Shutdown and error behavior

- Each native send has a `TimerTimeout` covering SEND and REPLY states. Receive waits also expire periodically so interruption can be observed.
- A positive receive ID denotes an ordinary message; pulse and error paths are handled separately. The sample never replies to a pulse.
- Private channels omit `_NTO_CHF_UNBLOCK`; this permits a timed-out sender to unblock independently. A subsequent reply can fail and is counted.
- Shutdown stops admission and closes the queue. The worker drains accepted items until the configured deadline; remaining items receive explicit failed outcomes. One already-active send may consume up to its existing send timeout, so this is a bounded experimental shutdown path, not a hard real-time guarantee.
- SIGINT/SIGTERM requests orderly termination through always-lock-free C11 atomic state, enforced at compile time. Internal stop errors preserve a separate genuine signal identity. Fixture delays check the shared stop state between short sleeps, including when a signal is handled by another role thread. Main avoids sending stop messages after cancellation to receivers that may already have exited.
- Queue admission and its event are recorded under one mutex before publication to the consumer. Closure is idempotent and wakes waiters. Per-producer trace buffers have single writers, and final sink/ledger serialization occurs after their writer threads join. Fatal receive failures request shutdown; response mismatches, collector errors and dropped events fail the run result.
- Abrupt process death or a failed output flush may leave no final manifest; such data must not be presented as a complete capture. The suite watchdog preserves that failure instead of treating a killed process as an expected negative outcome.
- Events are stored in preallocated per-producer buffers. Disk serialization occurs after role threads finish. Buffer overflow is counted and produces evidence loss, not silent success.

API semantics used here are documented in [ChannelCreate](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/channelcreate.html), [ConnectAttach](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/connectattach.html), [MsgSend](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgsend.html), [MsgReceive](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgreceive.html), [MsgReply](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgreply.html) and [TimerTimeout](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timertimeout.html). The code uses QNX 8's `rcvid_t` receive-ID type.

The review confirmed that private channels restrict attachment to the same process; `_NTO_SIDE_CHANNEL` keeps connection IDs separate from file descriptors; `TimerTimeout` must be followed immediately by the intended kernel call; and a late reply may fail after a sender timeout. QNX 8 documents receive IDs as signed 64-bit values in its [migration notes](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/kernel.html). Its [atomic_store reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/a/atomic_store.html) permits signal-handler use when the operation is lock-free. These source-review conclusions do not replace execution tests.

## Package the actual output on the host

Copy each full output directory without editing its input files. Each includes `run_meta.json`, producer JSONL files, `responses.json` and `telemetry.json`. Package separately:

```sh
python scripts/package_capture.py ./capture-pair/baseline --output ./baseline.capture.json
python scripts/package_capture.py ./capture-pair/async --output ./async.capture.json
```

The packager bounds actual file reads and final output size, hashes file bytes, retains original producer order, preserves nanoseconds as decimal strings and rejects unsafe paths, mixed clock scopes, duplicate event IDs and malformed data. It does not invent missing summaries; the core analyzer can diagnose an incomplete capture. Existing output files are never overwritten.

Import the resulting JSON envelopes into the host application. Inspect data quality first, then call timing, response equality, item identities, the sink's payload records and drain outcomes. A hash proves that a particular byte sequence was packaged; it does not authenticate the machine that produced it. Verification flags remain false until separately supported by actual review evidence.

## Host checks available now

```sh
python -m unittest tests.test_capture_package tests.test_native_verification -v
make -C qnx-sample host-test
```

The first command covers packaging and the native-record workflow using explicit synthetic unit tests. The second checks only portable queue admission, concurrent FIFO, admission-before-publication, overflow, close/drain wakeup and real host signal-to-thread atomic visibility. It never compiles `casebook_demo.c` or substitutes for QNX IPC tests.

## Native verification still required

Run the recorded build and target suite from [NATIVE_VERIFICATION.md](NATIVE_VERIFICATION.md), review its outcome report and reproduce the positive comparison through the host importer. Also measure instrumentation overhead and repeat target trials before generalizing performance. Virtualized sample results do not establish hardware deadlines, scheduler causation or production safety. Until the authorized SDK/target work is actually performed and reviewed, native build and execution remain unverified.
