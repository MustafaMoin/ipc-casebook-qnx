# Host setup and investigation

Install Python 3.10 or later and extract the entire release. The source launch uses the Python standard library. Keep the application folder and its subfolders together.

## Launch

- On Windows, double-click `01_APPLICATION/START_WINDOWS.bat`. From PowerShell in that directory, run `py -3 -m ipc_casebook serve --open`.
- On Linux or macOS, run `sh ./start.sh` from the application directory.
- Open the exact loopback address printed in the terminal. Use Ctrl+C in that terminal to stop the server. The default case store is `~/.ipc-casebook`.
- To launch without opening a browser, pass `--no-open` to the supplied launcher.
- To work in a separate store, run `python -m ipc_casebook serve --data-dir ./case-data --port 0 --open`.

## Investigate and share a case

1. Choose **Explore examples** and open **Slow synchronous telemetry**, or import an application-capture JSON or earlier case ZIP. Review the capture manifest and quality status first.
2. Select a request. Choose a timeline span or use **Read and select spans in a table**. Select a finding, jump to the evidence note and open a source record to see the exact JSON pointer.
3. Open a candidate and select both runs under **Compare runs**. Review workload compatibility, request timing, response equality and telemetry completion before interpreting the verdict.
4. In **Evidence package**, download the original JSON, the HTML report or a portable ZIP. To preserve both runs and the policy, include the current comparison. Import the exported ZIP into a fresh data directory to recompute the case.

The [codelab](CODELAB.md) walks through positive, incomplete, incompatible and incorrect cases. The [data contract](API_AND_DATA.md) describes the import schema.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Python cannot be found or is too old | Run `py -3 --version` or `python --version` and select an installed Python 3.10 or later. |
| Browser does not open, or a fixed port is in use | Open the address shown by the launcher. Choose `--port 0` for an available loopback port. |
| Missing or expired session | Reload the page. A server restart starts a new local session. |
| Import is rejected | Read the error for schema, size, ZIP integrity or conflicting run IDs. Preserve the original data for diagnosis and package independent complete captures separately. |
| Comparison is inconclusive | Inspect the workload, policy and provenance checks. Reanalyze both runs with a matching policy where appropriate. |
| Storage is busy or unavailable | Check directory access and free space. Let the current import or export finish. Use a fresh local directory to isolate a storage issue. |
| `qcc` is unavailable | Follow [QNX setup](QNX_SETUP.md) for the separately licensed toolchain. Host analysis and replay can run without it. |
