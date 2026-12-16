# Codelab: investigate an IPC case and replay the evidence

## What you will learn

Use the implemented host application to investigate a slow synthetic request, compare a candidate, reject a fast but incorrect change, and replay an exported case in a clean store.

**Data scope:** Every example in this walkthrough is synthetic. The exercises validate the host workflow; they do not establish that the native QNX source builds or runs. You do not need the QNX SDK for this codelab.

**Requirements:** Python 3.10+; the extracted project folder; a terminal. The host runtime uses only the Python standard library. No `pip install`, Node build, API key or AI subscription is required for these exercises.

Run commands from the project folder. The examples below use `python`; on Windows the equivalent launcher is `py -3`, and some Linux/macOS systems use `python3`. Confirm that the chosen command reports Python 3.10 or newer.

## 1. Inspect availability

```sh
python --version
python -m ipc_casebook doctor
python -m ipc_casebook examples
```

The doctor reports host and compiler availability. An absent `qcc` does not prevent the host exercise. Its native verification status remains separate.

The example catalog contains:

| Example ID | Intended lesson |
| --- | --- |
| `healthy` | Complete evidence and calls within budget. |
| `baseline` | A slow synchronous telemetry dependency. |
| `candidate` | Deferred work with recorded response and telemetry preservation. |
| `incomplete` | Missing evidence prevents an all-clear result. |
| `mismatch` | A changed workload prevents a valid improvement comparison. |
| `dropped-work` | Faster supplied timing does not excuse lost or duplicated work. |

## 2. Save the example inputs

Use a new `lab-output` folder for the first exercise. The CLI creates the destination folder. On repeated exercises, choose another folder name if you want to preserve earlier outputs.

```sh
python -m ipc_casebook examples baseline --out lab-output/baseline.capture.json
python -m ipc_casebook examples candidate --out lab-output/candidate.capture.json
python -m ipc_casebook examples dropped-work --out lab-output/dropped-work.capture.json
python -m ipc_casebook examples incomplete --out lab-output/incomplete.capture.json
python -m ipc_casebook examples mismatch --out lab-output/mismatch.capture.json
```

Open one file in a text editor. Find `manifest.source_kind`, `expected_producers`, `clock_domain_id`, the events, responses and telemetry evidence. Nanosecond timestamps remain decimal strings so their integer precision is preserved.

## 3. Analyze the baseline without importing it

```sh
python -m ipc_casebook analyze lab-output/baseline.capture.json --out lab-output/baseline.analysis.json --report lab-output/baseline.report.html
```

Open the HTML report. It is a standalone local file with no remote fonts, scripts or services.

Inspect these distinctions:

- **R001:** a complete request exceeds its declared call budget.
- **R002:** the union of nested synchronous intervals occupies part of the parent interval. This is not exclusive CPU time or proof of a scheduler fault.
- **R003:** invalid, missing or failed evidence limits the verdict.
- **R004:** a comparison must check context, timing and preserved behavior.

The baseline's failure is the intended fixture outcome. By default CLI exit code zero means the command completed; inspect the JSON verdict. Add `--fail-on-verdict` to receive exit 3 for a failed verdict or 4 for inconclusive evidence, while retaining the output files.

## 4. Import the inputs into a local case store

Use a fresh `.casebook-lab` directory for this exercise:

```sh
python -m ipc_casebook --data-dir .casebook-lab import lab-output/baseline.capture.json
python -m ipc_casebook --data-dir .casebook-lab import lab-output/candidate.capture.json
python -m ipc_casebook --data-dir .casebook-lab import lab-output/dropped-work.capture.json
python -m ipc_casebook --data-dir .casebook-lab import lab-output/incomplete.capture.json
python -m ipc_casebook --data-dir .casebook-lab import lab-output/mismatch.capture.json
python -m ipc_casebook --data-dir .casebook-lab runs
```

Their run IDs are `synthetic-baseline`, `synthetic-candidate`, `synthetic-dropped-work`, `synthetic-incomplete` and `synthetic-mismatch`.

Stored captures are immutable. Reusing a run ID with different capture content is rejected. Applying another analysis policy creates a revision; it does not rewrite the original input.

## 5. Compare the candidate and the negative cases

```sh
python -m ipc_casebook --data-dir .casebook-lab compare synthetic-baseline synthetic-candidate --out lab-output/comparison.json
python -m ipc_casebook --data-dir .casebook-lab compare synthetic-baseline synthetic-dropped-work --out lab-output/incorrect-comparison.json
python -m ipc_casebook --data-dir .casebook-lab compare synthetic-baseline synthetic-mismatch --out lab-output/mismatch-comparison.json
python -m ipc_casebook analyze lab-output/incomplete.capture.json --out lab-output/incomplete.analysis.json
```

Expected outcomes for these supplied fixtures:

| Result file | Expected `state` | Reason |
| --- | --- | --- |
| `comparison.json` | `pass` | The candidate satisfies the fixture's declared checks. |
| `incorrect-comparison.json` | `fail` | Missing/duplicated telemetry work prevents a successful correction. |
| `mismatch-comparison.json` | `inconclusive` | Different workloads cannot substantiate the claimed improvement. |
| `incomplete.analysis.json` | `summary.state = inconclusive` | The required recording evidence is incomplete. |

These are expected results of constructed inputs. They are not performance measurements from a target.

Inspect `functional.responses`, `functional.telemetry`, compatibility details and findings. Work-item identities matter as much as counts. When actual sink records are supplied, inspect payload equality and delivery counts too; absent sink evidence must not be described as proven payload equality.

## 6. Export the pinned comparison

For Windows PowerShell, extract the actual comparison ID and pass it to the CLI:

```powershell
$casebookComparisonId = (Get-Content lab-output/comparison.json -Raw | ConvertFrom-Json).comparison_id
py -3 -m ipc_casebook --data-dir .casebook-lab export synthetic-candidate --comparison-id $casebookComparisonId --out lab-output/casebook-comparison.zip
```

Alternatively, this Python one-liner works from a typical Windows or POSIX terminal after selecting the correct Python launcher. It passes arguments directly rather than constructing a shell command:

```sh
python -c "import json,sys,subprocess; c=json.load(open('lab-output/comparison.json',encoding='utf-8')); subprocess.run([sys.executable,'-m','ipc_casebook','--data-dir','.casebook-lab','export','synthetic-candidate','--comparison-id',c['comparison_id'],'--out','lab-output/casebook-comparison.zip'],check=True)"
```

The ZIP contains both original captures, their policies and analyses, reports, the comparison and a checksum index. Its comparison refers to the analysis revisions used when the comparison was created. Subsequent policy changes do not silently replace those revisions in the export.

## 7. Replay into a fresh store

Choose a `.casebook-lab-replay` directory that does not already contain cases:

```sh
python -m ipc_casebook --data-dir .casebook-lab-replay replay lab-output/casebook-comparison.zip
python -m ipc_casebook --data-dir .casebook-lab-replay runs
```

The replay result includes `replayed: true`, imported run IDs and the recomputed comparison ID. The importer verifies archive safety and file digests, then recomputes results from the capture and policy. It does not trust a supplied analysis merely because that analysis says “pass.”

A digest detects changed bytes. It does not independently authenticate where a capture originated. Synthetic provenance remains synthetic after a successful replay.

## 8. Explore the same cases in the UI

```sh
python -m ipc_casebook --data-dir .casebook-lab-replay serve --open
```

Use the address printed in the terminal. The server binds to loopback. If the default port is occupied, stop the existing instance or select a different port:

```sh
python -m ipc_casebook --data-dir .casebook-lab-replay serve --port 8766 --open
```

The interface has three work areas:

1. **Investigate:** select a request, inspect the application span timeline, follow a finding to its evidence and examine capture quality.
2. **Compare runs:** choose baseline/candidate, inspect compatibility and functional results, and read the comparison's limits.
3. **Evidence package:** download the original capture, standalone report or portable case ZIP.

Try the built-in example catalog for the negative cases. A rule-based evidence guide is available without an external LLM.

**UI verification note:** API and source/syntax checks passed during development. Rendered-browser interaction was not available in that environment; perform this walkthrough in your actual browser before recording or promising visual behavior.

## 9. Read the test evidence and native boundary

The automated suite can be run locally:

```sh
python -m unittest discover -s tests -v
```

Consult the packaged final validation report for the release's tested commands, count and environment. Some checks can be skipped when their required tool is unavailable; do not relabel skipped checks as passed.

The optional portable queue test uses a host C compiler. It does not execute QNX APIs. Native source and actual setup instructions are in [QNX_SETUP.md](QNX_SETUP.md). The D-drive delivery includes genuine results from a licensed QNX 8.0.0 VM. [Native results](../03_QNX_NATIVE_EVIDENCE/QNX_8_X86_64/README.md)

## Troubleshooting and completion

| Symptom | Next action |
| --- | --- |
| Python command is missing or too old | Select/install Python 3.10+; on Windows try `py -3 --version`. |
| `No module named ipc_casebook` | Open the terminal in the extracted project folder containing `ipc_casebook/`. |
| Port already in use | Choose another `--port`, then use the newly printed address. |
| Browser reports an expired local token | Reload the page after restarting the local service. |
| Run ID conflicts with immutable evidence | Preserve the original; give a genuinely new capture its own run ID. |
| ZIP integrity check fails | Obtain the intact original export; do not edit hashes to hide altered evidence. |
| Comparison is inconclusive | Read compatibility and data-quality findings rather than increasing tolerances to force a pass. |
| `qcc` is absent | Continue the host exercise; native capture is a separate setup task. |

Stop the local server with **Ctrl+C**. Keep the exported ZIP and report. Remove only the temporary lab folders you deliberately created if you no longer need them; the codelab does not automatically delete evidence.

You have completed the host exercise when you can explain the baseline observation, distinguish a passing candidate from the negative cases, and replay the case in a clean store without changing its provenance.
