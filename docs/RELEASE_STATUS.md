# IPC Casebook 0.2.0 release status

IPC Casebook runs on the host and analyzes the versioned QNX application-capture format. The MIT-licensed source and implementation history are public on [GitHub](https://github.com/MustafaMoin/ipc-casebook-qnx).

| Area | Evidence |
| --- | --- |
| Windows host suite | [Machine-readable results](../evidence/VALIDATION.json) and [test log](../evidence/VALIDATION.log), including API, CLI, engine, archives, storage and process concurrency. |
| Windows Chrome | [Executed browser report](../evidence/BROWSER_WINDOWS.json), including keyboard controls and 390/900/1440 px layouts. [Built-in 200% page zoom](../evidence/BROWSER_ZOOM_WINDOWS.json) also passed. |
| Comparison and replay | [Synthetic examples and replay results](../evidence/SYNTHETIC_RESULTS.json). A fast candidate that loses required work fails the functional gate. |
| Fresh host setup | [Host guide](HOST_GUIDE.md). The local runtime uses Python's standard library. |
| GitHub Actions | [Live host-matrix and browser runs](https://github.com/MustafaMoin/ipc-casebook-qnx/actions). |
| QNX compiler and target | QNX SDP 8.0 `qcc` build and six native scenarios passed on the x86-64 VirtualBox guest. [Native evidence](../03_QNX_NATIVE_EVIDENCE/QNX_8_X86_64/README.md) |
| Real QNX measurements | Three 64-request comparisons passed with preserved response and telemetry payloads. [Native timing and replay](../03_QNX_NATIVE_EVIDENCE/QNX_8_X86_64/README.md) |
| Accessibility | [Eight-state Chrome audit](../evidence/ACCESSIBILITY_WINDOWS.json) passed its automated and rendered contrast checks. A manual screen-reader run remains open. |
| Video and Devpost | Devpost confirmed submission before the cutoff. The entry includes the labeled Windows host demo. [Submitted project](https://devpost.com/software/ipc-casebook-for-qnx) |

The [40-item acceptance matrix](ACCEPTANCE_STATUS.csv) records the evidence and remaining work for each original criterion. The virtualized native runs establish functional behavior on the recorded target and workload. Hardware timing and instrumentation overhead require separate measurements.
