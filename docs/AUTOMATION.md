# Automation and repeatable verification

The [public Host validation workflow](https://github.com/MustafaMoin/ipc-casebook-qnx/actions) records each host and browser job. Local Windows outcomes are available in [host evidence](../evidence/VALIDATION.json) and [browser evidence](../evidence/BROWSER_WINDOWS.json). Each result applies to its own environment and recorded checks.

## Host checks

```sh
python scripts/validate_release.py
python scripts/build_demo_evidence.py
```

The first command discovers the host test suite, records individual outcomes, checks Python/JavaScript/shell syntax and writes source hashes. It does not declare a native QNX or rendered-browser pass. The second command creates explicitly synthetic demonstration captures, reports and a replayed comparison bundle.

The workflow schedules Python 3.10 and 3.12 on Linux, Windows and macOS. Tests requiring an optional local C compiler or Node report skips when those tools are absent. Inspect the artifact's passed, failed, error and skipped counts instead of assuming that a green job proves all platforms or optional tools were exercised.

## Use analysis as an automation gate

```sh
python -m ipc_casebook analyze capture.json --out analysis.json --report report.html --fail-on-verdict
python -m ipc_casebook compare BASELINE_RUN_ID CANDIDATE_RUN_ID --data-dir cases --out comparison.json --fail-on-verdict
```

| Exit code | Meaning |
| --- | --- |
| `0` | Gate verdict is `pass`; without the optional flag, the command completed successfully. |
| `2` | Usage, input, storage or execution error; inspect stderr. |
| `3` | The optional verdict gate observed a `fail`. |
| `4` | The optional verdict gate lacks a supported pass/fail conclusion: inconclusive, not applicable or unknown. |

Analysis/report outputs are written before a verdict exit. Preserve them on failure so a reviewer can inspect the reason. Default CLI behavior remains suitable for investigations: a successfully produced failed analysis still returns zero unless `--fail-on-verdict` is requested. A command's zero exit does not independently prove target provenance.

## Browser checks

`scripts/browser_smoke.py` starts a real temporary loopback server and exercises the UI. In an environment permitted to install and run browsers:

```sh
python -m pip install playwright
python -m playwright install chromium
python scripts/browser_smoke.py --artifacts browser_artifacts
```

These are optional development dependencies. The core app needs no pip installation. The browser job in the supplied workflow runs these checks and saves its report/screenshots. Publishing workflow source does not execute it; retain the actual run URL and artifact when it has completed. Manual native browser zoom, assistive technology and subjective visual review remain separate from automated checks.

## Concurrent local use

The CLI and server may share a **local filesystem** case directory. Mutations use a reentrant thread lock plus an operating-system lock on `.store.lock`, with a bounded 30-second acquisition timeout. Comparison selects its two revisions while holding that lock. Reanalysis returns its own saved revision even when another process writes immediately afterward. A normal exception or process exit releases ownership; the persistent lock file itself is not a stale-lock indicator and must not be removed while any application is running.

This is local coordination, not a distributed database. Network filesystem lock behavior is unsupported. Multi-file operations are not power-loss transactions; keep backups of original evidence. A worker process should construct its own `CaseStore` rather than inherit an in-use instance across `fork`.

## Primary implementation references

- [Python file locking on Unix](https://docs.python.org/3/library/fcntl.html)
- [Python Windows byte-range locking](https://docs.python.org/3/library/msvcrt.html)
- [GitHub checkout action](https://github.com/actions/checkout)
- [GitHub Python setup action](https://github.com/actions/setup-python)
- [GitHub artifact action](https://github.com/actions/upload-artifact)
- [Playwright Python CI guidance](https://playwright.dev/python/docs/ci)

The workflow uses the major versions shown in the official action READMEs checked during release preparation. Resolve and pin reviewed action commits if your repository's supply-chain policy requires immutable pins.
