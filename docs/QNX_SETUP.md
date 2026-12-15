# QNX integration and capture setup

## Verification status

**Native build and execution: UNVERIFIED.** This development environment has neither `qcc` nor a QNX QEMU target. The native source is an implementation awaiting a real SDK build and target test. The host capture packager and portable queue have separate host tests; those tests do not establish QNX correctness.

The host application can analyze and replay its labeled synthetic examples without installing QNX. That is the immediate usable route. Do not relabel those examples as native captures.

## Deliberate implementation scope

`qnx-sample/casebook_demo.c` uses actual QNX `ChannelCreate`, `ConnectAttach`, `MsgSend`, `MsgReceive` and `MsgReply` calls. One process contains client, controller and telemetry role threads, each with separate producer identity; asynchronous mode adds a worker. Private channels support same-process communication without requiring public-channel abilities. This release does **not** demonstrate process isolation or three independent processes. The smaller fixture avoids unrelated process supervision and public-channel setup while preserving native synchronous messaging.

The synchronous variant waits for a deliberately delayed telemetry response before replying to a control request. The asynchronous variant admits telemetry to a fixed-capacity queue and replies after admission. Its worker performs the same native telemetry call. Both response contracts are `value = 2 * request + 1`, with telemetry admission acknowledged. A full queue rejects the new item explicitly and marks that request as an error; it does not silently drop work or advertise successful equivalence.

Every accepted item must be accounted for by identity. The sink records payload values and delivery counts separately from sender acknowledgements: a timed-out sender does not prove the sink did no work. The analyzer's generic identity checks should be reviewed alongside these `sink_records` before claiming payload preservation.

## Prepare the actual SDK and target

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

## Run on the target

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

Arguments are bounded; run/session/revision identifiers accept letters, numbers, dots, underscores and hyphens. Try a smaller queue only as an explicitly named negative case. A queue-full error is expected evidence of the configured rejection policy, not a successful optimization.

### Shutdown and error behavior

- Each native send has a `TimerTimeout` covering SEND and REPLY states. Receive waits also expire periodically so interruption can be observed.
- A positive receive ID denotes an ordinary message; pulse and error paths are handled separately. The sample never replies to a pulse.
- Private channels omit `_NTO_CHF_UNBLOCK`; this permits a timed-out sender to unblock independently. A subsequent reply can fail and is counted.
- Shutdown stops admission and closes the queue. The worker drains accepted items until the configured deadline; remaining items receive explicit failed outcomes. One already-active send may consume up to its existing send timeout, so this is a bounded experimental shutdown path, not a hard real-time guarantee.
- SIGINT/SIGTERM requests orderly termination. Abrupt process death or a failed output flush may leave no final manifest; such data must not be presented as a complete capture.
- Events are stored in preallocated per-producer buffers. Disk serialization occurs after role threads finish. Buffer overflow is counted and produces evidence loss, not silent success.

API semantics used here are documented in [ChannelCreate](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/channelcreate.html), [ConnectAttach](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/connectattach.html), [MsgSend](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgsend.html), [MsgReceive](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgreceive.html), [MsgReply](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgreply.html) and [TimerTimeout](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timertimeout.html). The code uses QNX 8's `rcvid_t` receive-ID type.

## Package the actual output on the host

Copy each full output directory without editing its input files. Each includes `run_meta.json`, producer JSONL files, `responses.json` and `telemetry.json`. Package separately:

```sh
python scripts/package_capture.py ./capture-pair/baseline --output ./baseline.capture.json
python scripts/package_capture.py ./capture-pair/async --output ./async.capture.json
```

The packager hashes actual file bytes, retains original producer order, preserves nanoseconds as decimal strings and rejects unsafe paths, mixed clock scopes, duplicate event IDs and malformed data. It does not invent missing summaries; the core analyzer can diagnose an incomplete capture. Existing output files are never overwritten.

Import the resulting JSON envelopes into the host application. Inspect data quality first, then call timing, response equality, item identities, the sink's payload records and drain outcomes. A hash proves that a particular byte sequence was packaged; it does not authenticate the machine that produced it. Verification flags remain false until separately supported by actual review evidence.

## Host checks available now

```sh
python -m unittest tests.test_capture_package -v
make -C qnx-sample host-test
```

The second command checks only portable queue admission, overflow, FIFO, closure, draining and consumer wakeup. It never substitutes for native compilation or QNX IPC tests.

## Native verification still required

Record a successful actual build; run both modes; inspect response and telemetry equality; test queue-full and timeout scenarios; interrupt during work; inspect shutdown accounting; reproduce the same case through the host importer. Also measure instrumentation overhead and repeat runs before making performance claims. Virtualized sample results do not establish hardware deadlines, scheduler causation or production safety.
