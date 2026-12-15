#!/usr/bin/env python3
"""Check the shipped folder ZIP, then smoke-test its exact extracted source."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import zipfile


SMOKE = r'''
import json
from pathlib import Path
import sys
import threading
import urllib.request
from ipc_casebook import __version__
from ipc_casebook.engine import ENGINE_VERSION
from ipc_casebook.server import create_server
from ipc_casebook.storage import CaseStore

workspace = Path(sys.argv[1])
server = create_server(workspace / 'package-smoke-data', port=0)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
url = 'http://127.0.0.1:' + str(server.server_address[1])
try:
    def request(path, value=None, token=None):
        headers = {'Content-Type': 'application/json'}
        if token: headers['X-Casebook-Token'] = token
        req = urllib.request.Request(url + path,
            data=json.dumps(value).encode() if value is not None else None, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, response.read()
    _, raw = request('/api/v1/session')
    session = json.loads(raw)
    token = session['token']
    assets = {}
    for path in ('/', '/static/app.js', '/static/style.css'):
        status, data = request(path)
        assert status == 200 and data
        assets[path] = len(data)
    for name in ('baseline', 'candidate'):
        status, raw = request('/api/v1/examples/' + name + '/open', {}, token)
        assert status in (200, 201), raw
    _, raw = request('/api/v1/comparisons', {
        'baseline_run_id': 'synthetic-baseline', 'candidate_run_id': 'synthetic-candidate'}, token)
    comparison = json.loads(raw)
    assert comparison['state'] == 'pass', comparison
    _, raw = request('/api/v1/exports', {
        'run_id': 'synthetic-baseline', 'comparison_id': comparison['comparison_id']}, token)
    exported = json.loads(raw)
    _, bundle = request(exported['download_url'], token=token)
    fresh = CaseStore(workspace / 'package-replay-data')
    replay = fresh.import_bundle(bundle)
    assert fresh.get_comparison(replay['comparison_id']) == comparison
    assert fresh.get_raw_bytes('synthetic-baseline') == server.store.get_raw_bytes('synthetic-baseline')
    print(json.dumps({'version': __version__, 'engine': ENGINE_VERSION,
        'live_loopback_api': 'PASS', 'static_asset_delivery': assets,
        'comparison': comparison['state'], 'bundle_replay': 'PASS',
        'original_byte_equality': True, 'rendered_browser': 'NOT_RUN', 'native_qnx': 'NOT_RUN'}))
finally:
    server.shutdown()
    server.server_close()
    thread.join(5)
'''


def check_package(path):
    if path.stat().st_size > 100 * 1024 * 1024:
        raise ValueError("Source package exceeds 100 MiB compressed limit.")
    raw = path.read_bytes()
    record = {"schema_version": "casebook.source-package-check.v1",
              "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
              "archive": path.name, "archive_sha256": hashlib.sha256(raw).hexdigest(),
              "archive_bytes": len(raw), "status": "FAIL", "checks": [],
              "rendered_browser": "NOT_RUN", "native_qnx": "NOT_RUN", "published": False}
    with tempfile.TemporaryDirectory(prefix="casebook-package-") as temporary:
        root = Path(temporary)
        with zipfile.ZipFile(path) as archive:
            files = {}
            infos = archive.infolist()
            if len(infos) > 1024 or sum(item.file_size for item in infos) > 200 * 1024 * 1024:
                raise ValueError("Source package exceeds the member or expanded-size limit.")
            for item in infos:
                parts = PurePosixPath(item.filename).parts
                if (item.is_dir() or not parts or item.filename.startswith("/") or
                        "\\" in item.filename or ":" in item.filename or
                        any(p in (".", "..", "") for p in item.filename.split("/")) or
                        item.filename in files or item.file_size > 100 * 1024 * 1024):
                    raise ValueError("Invalid source package member: " + item.filename)
                if ((item.external_attr >> 16) & 0o170000) not in (0, 0o100000):
                    raise ValueError("Source package contains a link or special file.")
                files[item.filename] = archive.read(item)
            if sum(map(len, files.values())) > 200 * 1024 * 1024:
                raise ValueError("Source package exceeds 200 MiB expanded limit.")
            manifests = [name for name in files if name.endswith("/FILE_MANIFEST.json")]
            if len(manifests) != 1:
                raise ValueError("Expected one root FILE_MANIFEST.json.")
            manifest_path = PurePosixPath(manifests[0])
            prefix = str(manifest_path.parent) + "/"
            manifest = json.loads(files[manifests[0]])
            expected = {prefix + entry["path"]: entry for entry in manifest["files"]}
            if set(expected) != set(files) - {manifests[0]}:
                raise ValueError("Manifest file inventory differs from the archive.")
            for name, entry in expected.items():
                if len(files[name]) != entry["bytes"] or hashlib.sha256(files[name]).hexdigest() != entry["sha256"]:
                    raise ValueError("Manifest digest mismatch: " + name)
            for name, content in files.items():
                destination = root / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(content)
        record["checks"].append({"name": "archive_members_and_manifest_digests", "status": "PASS", "files": len(files)})
        source = root / manifest_path.parent / "01_APPLICATION"
        evidence = json.loads((source / "evidence/VALIDATION.json").read_text())
        source_entries = evidence["source_files"]
        for entry in source_entries:
            if (source.relative_to(root) / entry["path"]).as_posix() not in files:
                raise ValueError("Validated source entry is not a package member.")
            if hashlib.sha256((source / entry["path"]).read_bytes()).hexdigest() != entry["sha256"]:
                raise ValueError("Validated source changed: " + entry["path"])
        aggregate = hashlib.sha256(json.dumps(source_entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if aggregate != evidence["source_sha256"]:
            raise ValueError("Validated source index changed.")
        record["checks"].append({"name": "validated_source_matches_exact_archive", "status": "PASS", "source_sha256": aggregate})
        proc = subprocess.run([sys.executable, "-S", "-c", SMOKE, str(root)], cwd=source,
                              capture_output=True, text=True, timeout=30)
        if proc.returncode:
            raise ValueError("Extracted-source smoke failed: " + proc.stdout + proc.stderr)
        record["checks"].append({"name": "clean_extraction_without_site_packages", "status": "PASS",
                                  "details": json.loads(proc.stdout)})
        version = subprocess.run([sys.executable, "-S", "-m", "ipc_casebook", "--version"],
                                 cwd=source, capture_output=True, text=True, timeout=10)
        if version.returncode:
            raise ValueError("Packaged CLI entry point failed: " + version.stderr)
        record["checks"].append({"name": "packaged_cli_entry", "status": "PASS", "output": version.stdout.strip()})
    record["status"] = "PASS"
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        record = check_package(args.archive)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, zipfile.BadZipFile, subprocess.TimeoutExpired) as exc:
        record = {"schema_version": "casebook.source-package-check.v1", "status": "FAIL",
                  "archive": args.archive.name, "error": str(exc)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2))
    return 0 if record["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
