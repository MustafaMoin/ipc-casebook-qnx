"""Command line entry points. Runtime dependency: Python standard library only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import shutil
import sys
import webbrowser

from . import __version__
from .engine import CaptureError, analyze_capture
from .examples import get_example, list_examples
from .reports import render_report
from .storage import CaseStore, StorageError, parse_json


def _output(value, path=None):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if path:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


def _read(path):
    return parse_json(Path(path).read_bytes())


def _verdict_exit(state):
    """Opt-in automation gate: absent or unknown evidence never passes."""
    return 0 if state == "pass" else 3 if state == "fail" else 4


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ipc-casebook", description="Offline QNX IPC evidence investigation and replay.")
    parser.add_argument("--version", action="version", version="IPC Casebook " + __version__)
    parser.add_argument("--data-dir", default=str(Path.home() / ".ipc-casebook"), help="Private local case storage directory")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="Start the loopback UI")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--open", action=argparse.BooleanOptionalAction, default=False,
                       help="Open the local URL in your browser")
    commands.add_parser("doctor", help="Report host/native availability without claiming target verification")
    examples = commands.add_parser("examples", help="List or save explicitly synthetic examples")
    examples.add_argument("example_id", nargs="?")
    examples.add_argument("--out")
    analyze = commands.add_parser("analyze", help="Analyze a JSON capture without changing local case storage")
    analyze.add_argument("capture")
    analyze.add_argument("--policy")
    analyze.add_argument("--out")
    analyze.add_argument("--report")
    analyze.add_argument("--fail-on-verdict", action="store_true",
                         help="Exit 3 for fail or 4 for inconclusive/unknown evidence; still write outputs")
    imported = commands.add_parser("import", help="Import JSON capture or replay evidence ZIP into local storage")
    imported.add_argument("capture")
    replay = commands.add_parser("replay", help="Validate an evidence ZIP and recompute its analyses")
    replay.add_argument("bundle")
    commands.add_parser("runs", help="List locally stored investigations")
    compare = commands.add_parser("compare", help="Compare two stored runs")
    compare.add_argument("baseline")
    compare.add_argument("candidate")
    compare.add_argument("--policy")
    compare.add_argument("--out")
    compare.add_argument("--fail-on-verdict", action="store_true",
                         help="Exit 3 for fail or 4 for inconclusive/unknown evidence; still write outputs")
    export = commands.add_parser("export", help="Create a portable evidence bundle")
    export.add_argument("run_id")
    export.add_argument("--comparison-id")
    export.add_argument("--out", required=True)
    for command in commands.choices.values():
        command.add_argument("--data-dir", default=argparse.SUPPRESS, help="Private local case storage directory")
    args = parser.parse_args(argv)
    command = args.command or "serve"
    try:
        if command == "serve":
            from .server import create_server
            port = getattr(args, "port", 8765)
            if not 0 <= port <= 65535:
                raise StorageError("Port must be between 0 and 65535.")
            server = create_server(args.data_dir, port)
            url = "http://127.0.0.1:" + str(server.server_address[1])
            print("IPC Casebook " + __version__ + " · local evidence workbench", flush=True)
            print("Open: " + url, flush=True)
            print("Storage: " + str(server.store.root), flush=True)
            print("Synthetic examples are labeled. Native target verification is separate. Ctrl+C stops the server.", flush=True)
            if getattr(args, "open", False):
                webbrowser.open(url)
            try:
                server.serve_forever(poll_interval=0.25)
            except KeyboardInterrupt:
                print("\nServer stopped. Saved cases remain in your data directory.")
            finally:
                server.server_close()
            return 0
        if command == "doctor":
            _output({"version": __version__, "python": platform.python_version(), "host": platform.system(),
                     "runtime_dependencies": "Python standard library only", "qcc_available": shutil.which("qcc") is not None,
                     "qemu_available": shutil.which("qemu-system-x86_64") is not None,
                     "native_target_verified": False, "native_test_status": "NOT_RUN",
                     "next": "Follow docs/QNX_SETUP.md to build and capture on an actual QNX target."})
            return 0
        if command == "examples":
            _output(get_example(args.example_id) if args.example_id else {"examples": list_examples()}, args.out)
            return 0
        if command == "analyze":
            analysis = analyze_capture(_read(args.capture), _read(args.policy) if args.policy else None)
            _output(analysis, args.out)
            if args.report:
                Path(args.report).parent.mkdir(parents=True, exist_ok=True)
                Path(args.report).write_text(render_report(analysis), encoding="utf-8")
            return _verdict_exit(analysis.get("summary", {}).get("state")) if args.fail_on_verdict else 0
        store = CaseStore(args.data_dir)
        if command in ("import", "replay"):
            path = Path(args.bundle if command == "replay" else args.capture)
            data = path.read_bytes()
            result = store.import_bundle(data) if command == "replay" or path.suffix.lower() == ".zip" else store.import_capture(parse_json(data), original_bytes=data)
            _output(result)
        elif command == "runs":
            _output({"runs": store.list_runs()})
        elif command == "compare":
            result = store.compare(args.baseline, args.candidate, _read(args.policy) if args.policy else None)
            _output(result, args.out)
            return _verdict_exit(result.get("state")) if args.fail_on_verdict else 0
        elif command == "export":
            result = store.export(args.run_id, args.comparison_id)
            destination = Path(args.out)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(store.get_export(result["export_id"]))
            _output({**result, "saved_to": str(destination.resolve())})
        return 0
    except (CaptureError, StorageError, OSError, ValueError, KeyError) as exc:
        print("IPC Casebook: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
