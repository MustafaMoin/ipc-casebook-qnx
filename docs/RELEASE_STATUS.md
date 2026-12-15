# IPC Casebook 0.2.0 release status

IPC Casebook runs on the host and analyzes the versioned QNX application-capture format. The MIT-licensed source and implementation history are public on [GitHub](https://github.com/MustafaMoin/ipc-casebook-qnx).

| Area | Evidence |
| --- | --- |
| Windows host suite | [Machine-readable results](../evidence/VALIDATION.json) and [test log](../evidence/VALIDATION.log), including API, CLI, engine, archives, storage and process concurrency. |
| Windows Chrome | [Executed browser report](../evidence/BROWSER_WINDOWS.json), including keyboard controls and 390/900/1440 px layouts. [Built-in 200% page zoom](../evidence/BROWSER_ZOOM_WINDOWS.json) also passed. |
| Comparison and replay | [Synthetic examples and replay results](../evidence/SYNTHETIC_RESULTS.json). A fast candidate that loses required work fails the functional gate. |
| Fresh host setup | [Host guide](HOST_GUIDE.md). The local runtime uses Python's standard library. |
| GitHub Actions | [Live host-matrix and browser runs](https://github.com/MustafaMoin/ipc-casebook-qnx/actions). |
| QNX compiler and target | [SDK inventory](../evidence/QNX_ENVIRONMENT.json) and [VirtualBox readiness](../evidence/VIRTUALBOX_READINESS.json). The private network and a diskless x86-64 boot probe passed. License, compiler and target remain pending. See the [native build and six-scenario procedure](NATIVE_VERIFICATION.md). |
| Real QNX measurements | Unexecuted. The fixture medians of 44 ms and 4 ms describe generated host inputs. |
| Accessibility | [Eight-state Chrome audit](../evidence/ACCESSIBILITY_WINDOWS.json) passed its automated and rendered contrast checks. A manual screen-reader run remains open. |
| Video and Devpost | The owner controls the video and entry. This release provides no submission receipt. |

The [40-item acceptance matrix](ACCEPTANCE_STATUS.csv) records the evidence and remaining work for each original criterion. Virtualized target runs, when available, can establish functional behavior on the recorded target and workload. Hardware timing and instrumentation overhead require separate measurements.
