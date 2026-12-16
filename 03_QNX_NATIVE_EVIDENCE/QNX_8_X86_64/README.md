# QNX 8.0.0 x86-64 native verification

On 16 December 2026, QNX SDP 8.0 `qcc` (GCC 12.2.0) built the demo for `gcc_ntox86_64` on Windows with `-Wall -Wextra -Werror`. The compiler exited 0 and emitted no diagnostics. The executable copied back from the isolated VirtualBox guest matched the Windows build byte for byte. The guest reported QNX 8.0.0 and x86-64. [Target identity](target-identity.txt) · [Build record](capture-suite/build.json)

All six scenarios met their expected outcomes, with 96 passing checks in the record verifier. The baseline missed the timing budget as expected. The verifier confirmed queue-full rejection, an actual telemetry send timeout, drain expiry and SIGTERM interruption. Both positive runs returned all 64 correct responses and completed all 64 telemetry items, with matching sink payloads and no duplicate identities. A separate native probe exercised the demo's receive path with a real pulse followed by an ordinary request, and confirmed that an invalid channel records an error and requests shutdown. [Scenario results](capture-suite/results.tsv) · [Verification report](native-review/NATIVE_VERIFICATION.json) · [Receive probe log](receive-probe/receive_branch_target.log)

| Trial | Baseline median | Deferred median | Requests over the 10 ms budget |
| --- | ---: | ---: | ---: |
| 1 | 22.384 ms | 11.999 µs | 64 → 0 |
| 2 | 22.486 ms | 3.871 µs | 64 → 0 |
| 3 | 22.291 ms | 12.089 µs | 64 → 0 |

Each variant ran 64 requests per trial with 20 ms of injected telemetry work. The metric is caller-visible `MsgSend` latency. All three comparisons preserved responses and telemetry payloads. The report omits p95 because each run has fewer than 100 samples. The measurements apply to this guest and workload. [Repeated timing records](native-review/REPEATED_TIMING.json)

IPC Casebook imported all six suite captures, produced the passing comparison, exported the baseline and candidate, and reproduced the same comparison ID and metrics in a fresh store. Chrome rendered the actual pair with a passing result and the same response, telemetry and latency measurements. [Application replay](native-review/APPLICATION_NATIVE_REPLAY.json) · [Chrome check](native-review/BROWSER_NATIVE_COMPARISON.json) · [Open the comparison report](native-review/async.report.html) · [Download the replay bundle](native-review/native-qnx8-evidence.zip)

The raw suite and repeat directories preserve the recorded inputs. The verifier checks those files and their linkage. The observed SDK invocation, matched executable and SSH target session support the native execution claim. The verifier's machine-attestation flags retain their original meaning. Physical-target timing remains untested.

The native runs took place after the Devpost deadline. The original submission described native verification as pending. [Submitted project](https://devpost.com/software/ipc-casebook-for-qnx)
