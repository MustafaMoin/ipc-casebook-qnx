# Release status — IPC Casebook 0.2.0

**Profile H: implemented and tested host application, with native integration source awaiting QNX verification.**

The release implements the supported local investigation workflow: import, validate, analyze, inspect evidence, compare, report, export and replay. `evidence/VALIDATION.json` records the actual test count, environment, individual outcomes and source digests. `evidence/SYNTHETIC_RESULTS.json` records the fixture results and a clean replay of the comparison bundle.

## Status by area

| Area | Status | Evidence or concrete remaining action |
| --- | --- | --- |
| Analysis and comparison engine | Implemented; automated host tests pass | Engine v2: full decimal precision, complete runtime-error aggregation, bounded JSON nesting, independently tracked quality issues, validated comparison inputs and regression tests; see ENGINE_AUDIT.md. |
| Local API, CLI and storage | Implemented; automated host tests pass | Live HTTP tests, token/Origin boundaries, byte integrity, revision pinning, clean replay and process-safe concurrent writes. CLI supports an explicit verdict exit gate and executes with site-packages disabled. |
| UI implementation | Implemented; static checks pass | Functional API routes, linked background spans, policy editing, exact-byte downloads, async response guards, selector restoration and focus behavior. Node-backed DOM logic regressions pass; they do not render a browser. |
| Actual rendered UI / browser interaction | **NOT_RUN** | No browser binary was available. The Playwright browser download returned HTTP 403. The cloud browser could not reach the local server; its error page was subsequently unavailable under browser policy. No alternate route was used to bypass that restriction. |
| GitHub CI | Prepared; **NOT_RUN remotely** | .github/workflows/host-validation.yml includes host platform jobs and a real browser job; AUTOMATION.md describes artifact interpretation. |
| Browser QA follow-up | Prepared | `scripts/browser_smoke.py` and `docs/UI_REVIEW.md`; run with an installed browser on the user's host. |
| Native QNX C source and verification workflow | Implemented; **build/run UNVERIFIED** | `qnx-sample/`, `docs/QNX_SETUP.md` and `docs/NATIVE_VERIFICATION.md`. The native fixture is one process with role threads, not three isolated processes. |
| SDK/target availability | Unavailable here | `qcc`, x86-64 QEMU and aarch64 QEMU absent; actual doctor output is saved. |
| Portable queue and capture packager | Host tests pass | FIFO/admission/overflow/drain component checks and package-to-engine integration. They do not test native QNX IPC. |
| Real QNX timing / overhead | **NOT_RUN** | Collect genuine baseline/candidate captures, negative cases and instrumentation-overhead measurements on a target. |
| Windows/macOS execution | **NOT_RUN** | Launchers and portable source supplied; recorded automated host environment is Linux/Python 3.12. |
| Documentation / codelab | Written; CLI walkthrough exercised | README, architecture, API/data, QNX setup, Roman Urdu guide, demo/submission text. |
| Demo video | Script ready; **NOT_RECORDED** | Record the actual release after the browser walkthrough; keep synthetic status visible. |
| Public repository / video publication | **NOT_DONE** | No authenticated public destination or owner account was supplied. Local source/release package is ready for review. |
| Hackathon entry | **NOT_SUBMITTED** | No submission receipt exists. Publishing a file or preparing text is not an entered competition. |

## Claims supported now

- The host engine deterministically analyzes the supplied application-capture schema.
- Complete valid intervals use exact nanosecond calculations and evidence references.
- A faster candidate cannot pass by dropping expected work, changing responses or hiding recorded runtime errors.
- Original capture bytes and pinned analysis policies can be preserved and replayed offline.
- The local API and CLI execute the complete supported host flow in automated tests.

## Claims not supported by this release evidence

There is no verified QNX build, native execution, measured QNX speedup, real-time guarantee, universal root-cause detector, completed browser walkthrough, adoption study, sponsor endorsement, acquisition agreement or prize guarantee. The small fixture pair's 44 ms and 4 ms medians are generated inputs, not QNX measurements.

## Remaining concrete gates

1. Run the supplied browser smoke and manual keyboard/zoom checklist on a host with a browser; fix any observed rendering or interaction defects.
2. Initialize authorized QNX SDP 8.0, build the native sample and retain actual compiler output.
3. Execute baseline, async, overflow, timeout and interrupted-drain cases on a QNX target. Package the real outputs and inspect them in the host tool.
4. Record the under-three-minute demo against the same release, using wording supported by the actual evidence route.
5. Publish the approved source/license and video to the entrant's authorized destinations, verify signed-out access, and complete the organizer's actual submission flow.

All forty original planning acceptance items are mapped in `docs/ACCEPTANCE_STATUS.csv`; partial, unrun and deferred work remains explicitly labeled. This source release does not claim that every future platform extension from the roadmap is implemented.
