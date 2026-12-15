# IPC Casebook for QNX — Demo and Submission

## Release truth sheet

This release contains an implemented **local host analyzer** using Python 3.10+ and the standard library, a CLI, a loopback HTTP API, an HTML/CSS/JavaScript interface, six labeled synthetic examples, HTML reports and portable evidence ZIPs. Its deterministic engine implements R001–R004, response checks, telemetry identity accounting and optional sink payload/delivery checks.

The source also contains a native QNX sample using real message-passing APIs. **Native compilation and target execution are UNVERIFIED:** `qcc` and QEMU were unavailable in the development environment. The native sample is one process with client/controller/telemetry role threads, plus a worker in asynchronous mode; it is not a three-process isolation demonstration.

Automated host checks, UI source/syntax checks and API checks have passed. Use the release's final validation report for the exact test count and commands. **Rendered-browser walkthrough: NOT_RUN.** A usable local browser was unavailable and the cloud browser could not connect to the workspace service. The UI must receive a real visual/interaction walkthrough before recording the demo.

**Publication status:** public repository NOT_DONE; recorded demo NOT_DONE; video upload NOT_DONE; Devpost entry/submission NOT_DONE. No public URLs are invented in this document.

## 1. What the demonstration must establish

The story is one engineering investigation:

1. A supplied request violates a declared latency budget.
2. Its synchronous telemetry span is visible with source-event evidence.
3. A candidate is compared only after checking compatible context.
4. A faster candidate must also preserve the recorded response and background work.
5. An incomplete or incorrect case remains visibly inconclusive or failed.
6. Another local installation can replay the exported input and policy.

All shipped example durations are **constructed synthetic input**, not measurements from QNX execution. Keep the source badge visible. Findings describe application-observed intervals; they do not identify exact kernel wait states or establish a hard real-time bound.

## 2. Recording preparation

- Launch the application from the release folder and use a clean local data directory for the recording.
- Complete the visual walkthrough first: example catalog, request selection, evidence panel, comparison, negative case, report and ZIP download.
- Rehearse against the exact release and source revision being submitted. Record the release identifier in the accompanying description.
- Keep text readable, select only relevant windows, and close unrelated notifications.
- Prepare the baseline, candidate, dropped-work and incomplete cases. Do not change their source labels.
- Have a second clean data directory ready for the CLI ZIP replay shown near the end.
- If a UI action fails the walkthrough, fix it and record a verified path. Do not substitute an animation for a working interaction.

## 3. English demo script — 2 minutes 40 seconds

The script describes the implemented **host scope**. It becomes footage only after these actions have actually been recorded. Rehearse the narration at a comfortable pace; shorten sentences before speeding up the interface.

| Time | Visible action | Narration |
| --- | --- | --- |
| 0:00–0:18 | Title, local application and synthetic-source badge. | “IPC Casebook for QNX is a local evidence workbench for an application-owned IPC capture format. This demonstration uses explicitly synthetic examples. The host analyzer is implemented; native QNX compilation and execution remain unverified.” |
| 0:18–0:35 | Briefly show the native source's actual send/receive/reply call sites, then open **Slow synchronous telemetry**. | “The supplied integration source uses QNX message passing. The host measures paired send-call intervals, follows declared synchronous dependencies and preserves their original evidence. It does not infer hidden kernel states.” |
| 0:35–1:00 | Select an over-budget request, its nested span and an evidence reference. | “This fixture crosses its declared request budget. Selecting the finding reveals the exact records and nested telemetry interval. The observation is separate from the hypothesis: this dependency is something to investigate, not a proven universal root cause.” |
| 1:00–1:25 | Open **Deferred telemetry candidate**; compare it with the baseline. Show compatibility and functional sections. | “The candidate comparison checks workload, policy, instrumentation and target context. Timing is only one part of the result. Recorded responses and every expected telemetry identity must also satisfy their checks. Optional sink records add payload and delivery validation.” |
| 1:25–1:48 | Open **Fast but incorrect change** and compare against the baseline. | “Here is a deliberately misleading optimization: the supplied timing is faster, but work is missing and an item completes twice. The tool reports failure. Faster numbers cannot turn broken behavior into a successful fix.” |
| 1:48–2:05 | Open **Incomplete recording** and its quality details. | “Missing endpoints and collector summaries remain visible. A partial recording cannot receive an all-clear verdict. The interface tells the reviewer which evidence is missing.” |
| 2:05–2:28 | Export a case ZIP; replay it through the CLI into a fresh data directory; show the resulting analysis. | “The evidence package preserves the original capture, policy, analysis and report. Replay checks file integrity and recomputes the analysis locally. Comparison exports retain the analysis revisions used in the original comparison.” |
| 2:28–2:40 | Show the source folder, codelab and verification-status section. | “The source and reproduction guide make the supported workflow inspectable. Our next verification step is an actual QNX capture and a measured experiment. These synthetic results are not presented as native performance evidence.” |

### Claims to keep precise

| Say | Meaning |
| --- | --- |
| “Configured call-budget violation” | A complete application-call interval exceeds the declared threshold. |
| “Nested interval occupancy” | The union of valid synchronous child intervals within the parent, without double counting overlap. |
| “Candidate passes these recorded checks” | The verdict applies to this supplied experiment and declared policy. |
| “Immutable original capture and versioned analysis” | Reanalysis creates another analysis revision; the stored original remains unchanged. |
| “Integrity-checked replay” | Digests detect altered bytes; they are not independent authentication of a target machine. |
| “Rule-based evidence guide” | A deterministic explanation generated locally, without an external LLM call. |

## 4. Devpost copy — current implemented scope

The following draft reflects the built host product. Replace the link fields only after publication. Confirm every claim against the final release and your visual walkthrough before submission.

### Project name

**IPC Casebook for QNX**

### Short description

A local workbench for inspecting QNX application IPC evidence, comparing a correction and replaying the case without losing its context.

### Inspiration

A faster reply is useful only when the application still does the work it owes its callers. We focused on the investigation between “this request was slow” and “this change preserved behavior.” We wanted the explanation, original records, comparison policy and correctness evidence to travel together.

The intended users are developers investigating application-owned QNX IPC flows. Developer demand and adoption remain hypotheses to validate; we do not claim sponsor endorsement or measured productivity gains.

### What it does

IPC Casebook is a working local host application with a CLI, browser interface and loopback API. It imports the supported capture envelope, preserves its original bytes, validates provenance and event structure, reconstructs complete synchronous call intervals and identifies declared call-budget violations.

The interface connects requests, nested spans, findings and original event references. Its comparison checks context compatibility before evaluating timing, responses and telemetry identity accounting. When supplied, sink records additionally support payload equality and delivery-count checks. Missing evidence remains inconclusive, and recorded failures remain failed.

The application exports a portable ZIP containing the capture, policy, derived analysis and readable report. Replay validates member digests and recomputes the analysis. A comparison export pins both analysis revisions, even if a run is reanalyzed later.

Six synthetic examples demonstrate a healthy path, a slow synchronous dependency, a deferred-work candidate, an incomplete recording, an incompatible workload and a fast but incorrect change.

### How we built it

The host runtime uses Python 3.10+ and its standard library. The interface uses local HTML, CSS and JavaScript without a frontend package-install step. Core analysis and replay work without an external AI account or service. Explanations are deterministic and tied to recorded findings.

The native integration source uses QNX `MsgSend`, `MsgReceive`, `MsgReply`, private channels and bounded timeouts. It implements baseline and bounded asynchronous telemetry variants with explicit admission, rejection and drain accounting. This sample uses one process with distinct role threads.

**Verification boundary:** Native QNX build and execution have not been performed in the available environment. Current demonstrated inputs are synthetic. The project does not claim measured QNX speedups, arbitrary third-party trace support, process isolation, automatic production repair or hard real-time certification.

### Challenges

The difficult parts were preserving exact timestamps, separating synchronous parentage from asynchronous follows-from relationships, accounting for missing and duplicated work, keeping comparisons pinned to the correct policies, and ensuring malformed evidence could not become a misleading pass.

### Accomplishments

The implemented host path covers import, deterministic investigation, compatibility-aware comparison, report generation and clean replay. Automated tests cover ordinary and adversarial inputs, evidence integrity, API boundaries and functional checks. The release validation report records the exact test results.

The interface is implemented and its source and API integration have been checked. Its rendered-browser walkthrough was not available in the development environment and remains a release verification step before recording a visual demonstration.

### What we learned

Observation, hypothesis and verification need different labels. Deferred work must be checked by identity, not merely by a smaller timing number. A reproducible incident is more useful when its original evidence and policy remain inspectable after the first investigation.

### What's next

Build and execute the native sample with an actual QNX 8 toolchain, collect real captures, validate the UI in the intended browsers, measure instrumentation overhead, and obtain feedback from QNX developers before widening the supported input formats.

### AI assistance disclosure

AI assistance was used in development and documentation. The product's analysis engine and evidence guide are deterministic code; this release does not present an LLM-generated diagnosis as a measured result.

### Publication fields

- Public repository: **NOT PUBLISHED — add the actual URL after publication.**
- Release/commit: **Add the immutable submitted release reference.**
- Public demo video: **NOT RECORDED / NOT UPLOADED — add the actual URL later.**
- Codelab URL: **Publish the included codelab, then add its actual public URL.**
- Devpost submission: **NOT SUBMITTED.**

## 5. Final submission handoff

Check the current [official rules](https://qnx.devpost.com/rules) and [submission overview](https://qnx.devpost.com/) against the final artifacts. The previously verified cutoff is **15 December 2026, 14:00 EST — 16 December 2026, 00:00 Pakistan time**. Do not assume that later development changes update an already-closed entry.

Before publishing, confirm the actual public source license, the chosen Developer Tooling & Host Tools category, the release identifier, the English description, the real public video and reproduction instructions. Check links from a signed-out browser. Save the actual submission confirmation; a local package or saved draft is not proof of an entered submission.

The entrant handles account sign-ins, final public-content review and submission authorization. This package does not itself create a repository, upload a video or enter the competition. Prize selection and future adoption remain external decisions.
