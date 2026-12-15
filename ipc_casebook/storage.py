"""Local immutable captures, versioned analyses, and portable evidence bundles."""
from __future__ import annotations

import copy
import errno
import hashlib
import io
import json
import os
import math
from pathlib import Path, PurePosixPath
import stat
import tempfile
import threading
import time
import weakref
from datetime import datetime, timezone
import zipfile
import zlib

from .engine import MAX_JSON_DEPTH, CaptureError, analyze_capture, compare_analyses

MAX_IMPORT_BYTES = 50 * 1024 * 1024
MAX_BUNDLE_FILES = 64
MAX_EXPANDED_BYTES = 100 * 1024 * 1024


class StorageError(ValueError):
    """A case cannot be saved, recovered, or replayed safely."""


def canonical_bytes(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False,
                          sort_keys=True, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise StorageError("Value must be finite JSON with valid Unicode text.") from exc


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise StorageError("Duplicate JSON property: " + ascii(key[:80]))
        result[key] = value
    return result


def parse_json(data, max_bytes=MAX_IMPORT_BYTES, max_depth=MAX_JSON_DEPTH):
    if not isinstance(data, (bytes, bytearray)):
        raise StorageError("JSON input must be UTF-8 bytes.")
    if len(data) > max_bytes:
        raise StorageError("JSON exceeds this operation's size limit.")
    def reject_constant(value):
        raise StorageError("Non-finite JSON numbers are not supported: " + value)
    try:
        result = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_pairs,
                            parse_constant=reject_constant)
        pending = [(result, 0)]
        while pending:
            value, depth = pending.pop()
            if isinstance(value, (dict, list)) and depth >= max_depth:
                raise StorageError("JSON nesting exceeds the " + str(max_depth) + "-level limit.")
            if isinstance(value, dict):
                for key, item in value.items():
                    key.encode("utf-8")
                    pending.append((item, depth + 1))
            elif isinstance(value, list):
                pending.extend((item, depth + 1) for item in value)
            elif isinstance(value, str):
                value.encode("utf-8")
            elif isinstance(value, float) and not math.isfinite(value):
                raise StorageError("Non-finite JSON numbers are not supported.")
        return result
    except StorageError:
        raise
    except (ValueError, RecursionError) as exc:
        raise StorageError("Invalid UTF-8 JSON capture.") from exc


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, filename = tempfile.mkstemp(prefix=".casebook-", suffix=".tmp", dir=path.parent)
    temporary = Path(filename)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _key(value):
    if not isinstance(value, str) or not value or value in (".", "..") or len(value) > 512:
        raise StorageError("Invalid or missing identifier.")
    try:
        return digest(value.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise StorageError("Identifier must contain valid Unicode text.") from exc


class _StoreLock:
    """Reentrant thread + process lock for a local case directory.

    The lock file is persistent. Removing it while the app is running would
    create a second lock domain, so only an OS lock (never file existence)
    represents ownership. Locks are released by the OS if a process exits.
    """
    def __init__(self, root, timeout=30.0):
        self.path = root / ".store.lock"
        self.timeout = timeout
        self._thread_lock = threading.RLock()
        self._depth = 0
        self._stream = None

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        if not self._thread_lock.acquire(timeout=self.timeout):
            raise StorageError("Case storage is busy. Retry after the current operation finishes.")
        if self._depth:
            self._depth += 1
            return self
        try:
            descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
            self._stream = os.fdopen(descriptor, "r+b", buffering=0)
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        self._stream.seek(0)
                        msvcrt.locking(self._stream.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self._stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._depth = 1
                    return self
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    if time.monotonic() >= deadline:
                        raise StorageError("Case storage is busy. Retry after the current operation finishes.") from exc
                    time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        except BaseException:
            self._depth = 0
            if self._stream is not None:
                self._stream.close()
                self._stream = None
            self._thread_lock.release()
            raise

    def __exit__(self, exc_type, exc, traceback):
        self._depth -= 1
        try:
            if not self._depth:
                try:
                    if os.name == "nt":
                        import msvcrt
                        self._stream.seek(0)
                        msvcrt.locking(self._stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self._stream.fileno(), fcntl.LOCK_UN)
                finally:
                    self._stream.close()
                    self._stream = None
        finally:
            self._thread_lock.release()


_LOCKS = weakref.WeakValueDictionary()
_LOCKS_GUARD = threading.Lock()


def _shared_lock(root):
    # Multiple CaseStore objects in one process must share the same RLock;
    # OS file locking alone does not provide portable same-process semantics.
    key = (os.getpid(), os.path.normcase(str(root)))
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _StoreLock(root)
            _LOCKS[key] = lock
        return lock


def _exceeds_compression_ratio(info):
    return info.file_size > 1024 * 1024 and info.file_size > 200 * max(1, info.compress_size)


def _write_bundle(files, uncompressed=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            compression = zipfile.ZIP_STORED if name in uncompressed else zipfile.ZIP_DEFLATED
            archive.writestr(info, content, compress_type=compression, compresslevel=6)
        excessive = {info.filename for info in archive.infolist() if _exceeds_compression_ratio(info)}
    return buffer.getvalue(), excessive


def read_bundle(data):
    """Validate an in-memory bundle; never extract archive paths to disk."""
    if len(data) > MAX_IMPORT_BYTES:
        raise StorageError("Bundle exceeds the 50 MiB import limit.")
    files = {}
    expanded = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_BUNDLE_FILES:
                raise StorageError("Bundle has too many files.")
            for info in infos:
                name = info.filename
                path = PurePosixPath(name)
                if (not name or "\\" in name or name.startswith("/") or
                    ":" in name or any(part in (".", "..", "") for part in name.split("/")) or
                    len(path.parts) > 5 or len(name) > 240):
                    raise StorageError("Unsafe archive path.")
                if info.is_dir():
                    raise StorageError("Bundle must contain files, not directory entries.")
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG)):
                    raise StorageError("Archive links and special files are not accepted.")
                if info.flag_bits & 1:
                    raise StorageError("Encrypted bundles are not supported.")
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise StorageError("Only stored or deflated ZIP members are supported.")
                if name in files:
                    raise StorageError("Duplicate archive member.")
                expanded += info.file_size
                if expanded > MAX_EXPANDED_BYTES or info.file_size > MAX_IMPORT_BYTES:
                    raise StorageError("Expanded bundle exceeds the size limit.")
                if _exceeds_compression_ratio(info):
                    raise StorageError("Archive compression ratio exceeds the safety limit.")
                content = archive.read(info)
                if len(content) != info.file_size:
                    raise StorageError("Archive member size mismatch.")
                files[name] = content
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError, zlib.error) as exc:
        raise StorageError("Unreadable or damaged ZIP evidence bundle.") from exc
    if "bundle.json" not in files:
        raise StorageError("ZIP must be an IPC Casebook evidence bundle with bundle.json.")
    manifest = parse_json(files["bundle.json"])
    if not isinstance(manifest, dict) or manifest.get("schema_version") != "casebook.bundle.v1":
        raise StorageError("Unsupported evidence bundle schema.")
    expected = manifest.get("files")
    if not isinstance(expected, dict) or set(expected) != set(files) - {"bundle.json"}:
        raise StorageError("Bundle file index does not match archive members.")
    for name, checksum in expected.items():
        if not isinstance(checksum, str) or checksum != digest(files[name]):
            raise StorageError("Bundle integrity check failed for " + name)
    captures = manifest.get("captures")
    if not isinstance(captures, list) or not captures or len(captures) > 2:
        raise StorageError("Bundle must contain one or two capture descriptors.")
    parsed = []
    for item in captures:
        if (not isinstance(item, dict) or not isinstance(item.get("path"), str) or
            not isinstance(item.get("policy_path"), str) or item.get("path") not in files or
            item.get("policy_path") not in files):
            raise StorageError("Bundle capture descriptor is invalid.")
        capture = parse_json(files[item["path"]])
        policy = parse_json(files[item["policy_path"]])
        if (not isinstance(capture, dict) or not isinstance(capture.get("manifest"), dict) or
            not isinstance(policy, dict)):
            raise StorageError("Bundle capture and policy must be JSON objects.")
        if not isinstance(capture["manifest"].get("run_id"), str):
            raise StorageError("Bundle capture manifest needs a string run ID.")
        if item.get("run_id") != capture.get("manifest", {}).get("run_id"):
            raise StorageError("Bundle capture ID disagrees with its original manifest.")
        parsed.append((capture, policy, files[item["path"]]))
    primary = manifest.get("primary_run_id")
    if primary not in [capture.get("manifest", {}).get("run_id") for capture, _, _ in parsed]:
        raise StorageError("Bundle primary capture is missing.")
    pairing = manifest.get("comparison")
    if pairing is not None:
        available_ids = {capture.get("manifest", {}).get("run_id") for capture, _, _ in parsed}
        if (not isinstance(pairing, dict) or
            not isinstance(pairing.get("baseline_run_id"), str) or
            not isinstance(pairing.get("candidate_run_id"), str) or
            pairing.get("baseline_run_id") not in available_ids or
            pairing.get("candidate_run_id") not in available_ids or
            pairing.get("baseline_run_id") == pairing.get("candidate_run_id") or
            not isinstance(pairing.get("policy", {}), dict)):
            raise StorageError("Bundle comparison descriptor is invalid.")
    return manifest, parsed


class CaseStore:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self._root = self.root
        if os.name == "nt":
            # Hash-named runs and revisions can exceed the legacy Windows path limit.
            path = str(self.root)
            if not path.startswith("\\\\?\\"):
                extended = "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path
                self._root = Path(extended)
        for name in ("runs", "comparisons", "exports"):
            (self._root / name).mkdir(parents=True, exist_ok=True)
        self.lock = _shared_lock(self._root)

    def _run_dir(self, run_id):
        return self._root / "runs" / _key(run_id)

    def _metadata(self, run_id):
        path = self._run_dir(run_id) / "metadata.json"
        if not path.is_file():
            raise KeyError("Run not found.")
        result = parse_json(path.read_bytes())
        if result.get("run_id") != run_id:
            raise StorageError("Stored run identifier mismatch.")
        return result

    def get_raw_bytes(self, run_id):
        meta = self._metadata(run_id)
        raw = (self._run_dir(run_id) / "capture.json").read_bytes()
        if digest(raw) != meta["original_bytes_sha256"]:
            raise StorageError("Stored original capture bytes failed integrity verification.")
        if digest(canonical_bytes(parse_json(raw))) != meta["capture_digest"]:
            raise StorageError("Stored original capture failed integrity verification.")
        return raw

    def get_raw(self, run_id):
        return parse_json(self.get_raw_bytes(run_id))

    def get_analysis(self, run_id, analysis_id=None):
        meta = self._metadata(run_id)
        analysis_id = analysis_id or meta["current_analysis_id"]
        path = self._run_dir(run_id) / "analyses" / (_key(analysis_id) + ".json")
        if not path.is_file():
            raise KeyError("Analysis revision not found.")
        analysis = parse_json(path.read_bytes(), max_bytes=MAX_EXPANDED_BYTES, max_depth=MAX_JSON_DEPTH + 8)
        if analysis.get("run_id") != run_id or analysis.get("analysis_id") != analysis_id:
            raise StorageError("Stored analysis identifier mismatch.")
        if analysis.get("content_digest") != digest(canonical_bytes({k: v for k, v in analysis.items() if k != "content_digest"})):
            raise StorageError("Stored analysis failed integrity verification. Reanalyze the preserved capture.")
        return analysis

    def _summary(self, analysis, metadata):
        return {"run_id": analysis["run_id"], "analysis_id": analysis["analysis_id"],
                "label": analysis.get("manifest", {}).get("label", analysis["run_id"]),
                "source_kind": analysis.get("source_kind"),
                "created_at": metadata["created_at"], "summary": analysis.get("summary", {}),
                "quality": analysis.get("quality", {}), "functional": analysis.get("functional", {}),
                "revision_count": len(metadata.get("analysis_ids", []))}

    def list_runs(self):
        with self.lock:
            result = []
            for path in (self._root / "runs").glob("*/metadata.json"):
                meta = parse_json(path.read_bytes())
                result.append(self._summary(self.get_analysis(meta["run_id"]), meta))
            return sorted(result, key=lambda item: (item["created_at"], item["run_id"]), reverse=True)

    def import_capture(self, capture, policy=None, original_bytes=None):
        if not isinstance(capture, dict):
            raise StorageError("Capture must be a JSON object.")
        raw_canonical = canonical_bytes(capture)
        if len(raw_canonical) > MAX_IMPORT_BYTES:
            raise StorageError("Capture exceeds the import limit.")
        # Bound depth and reject invalid scalar text before deepcopy/analysis.
        parse_json(raw_canonical)
        if policy is not None:
            parse_json(canonical_bytes(policy))
        analysis = analyze_capture(copy.deepcopy(capture), copy.deepcopy(policy))
        analysis_bytes = canonical_bytes(analysis)
        if len(analysis_bytes) > MAX_EXPANDED_BYTES:
            raise StorageError("Derived analysis exceeds 100 MiB. Split the capture into smaller complete runs.")
        run_id = analysis["run_id"]
        capture_digest = digest(raw_canonical)
        raw = original_bytes if original_bytes is not None else raw_canonical
        if canonical_bytes(parse_json(raw)) != raw_canonical:
            raise StorageError("Raw import bytes disagree with the parsed capture.")
        with self.lock:
            directory = self._run_dir(run_id)
            if (directory / "metadata.json").exists():
                meta = self._metadata(run_id)
                if meta["capture_digest"] != capture_digest:
                    raise StorageError("This run ID already has a different immutable capture. Use a new run ID.")
            else:
                meta = {"run_id": run_id, "capture_digest": capture_digest,
                        "original_bytes_sha256": digest(raw),
                        "created_at": datetime.now(timezone.utc).isoformat(), "analysis_ids": []}
                _write(directory / "capture.json", raw)
            analysis_id = analysis["analysis_id"]
            _write(directory / "analyses" / (_key(analysis_id) + ".json"), analysis_bytes)
            if analysis_id not in meta["analysis_ids"]:
                meta["analysis_ids"].append(analysis_id)
            meta["current_analysis_id"] = analysis_id
            _write(directory / "metadata.json", canonical_bytes(meta))
            return self._summary(analysis, meta)

    def reanalyze(self, run_id, policy):
        if not isinstance(policy, dict):
            raise StorageError("Policy must be a JSON object.")
        with self.lock:
            saved = self.import_capture(self.get_raw(run_id), policy)
            return self.get_analysis(run_id, saved["analysis_id"])

    def compare(self, baseline_run_id, candidate_run_id, policy=None):
        if baseline_run_id == candidate_run_id:
            raise StorageError("Choose two different captures to compare.")
        with self.lock:
            baseline = self.get_analysis(baseline_run_id)
            candidate = self.get_analysis(candidate_run_id)
            result = compare_analyses(baseline, candidate, policy)
            result["baseline_analysis_id"] = baseline["analysis_id"]
            result["candidate_analysis_id"] = candidate["analysis_id"]
            encoded = canonical_bytes(result)
            if len(encoded) > MAX_EXPANDED_BYTES:
                raise StorageError("Derived comparison exceeds 100 MiB. Reduce redundant metadata or split the experiment into smaller complete runs.")
            _write(self._root / "comparisons" / (_key(result["comparison_id"]) + ".json"), encoded)
            return result

    def get_comparison(self, comparison_id):
        path = self._root / "comparisons" / (_key(comparison_id) + ".json")
        if not path.is_file():
            raise KeyError("Comparison not found.")
        result = parse_json(path.read_bytes(), max_bytes=MAX_EXPANDED_BYTES, max_depth=MAX_JSON_DEPTH + 8)
        if result.get("comparison_id") != comparison_id:
            raise StorageError("Stored comparison identifier mismatch.")
        if result.get("content_digest") != digest(canonical_bytes({k: v for k, v in result.items() if k != "content_digest"})):
            raise StorageError("Stored comparison failed integrity verification.")
        return result

    def export(self, run_id, comparison_id=None):
        from .reports import render_report
        with self.lock:
            comparison = self.get_comparison(comparison_id) if comparison_id else None
            run_ids = [run_id]
            if comparison:
                paired = [comparison["baseline_run_id"], comparison["candidate_run_id"]]
                if run_id not in paired:
                    raise StorageError("The comparison does not include this run.")
                run_ids = paired
            files = {}
            captures = []
            for number, capture_id in enumerate(run_ids):
                revision = None
                if comparison:
                    prefix = "baseline" if number == 0 else "candidate"
                    revision = comparison.get(prefix + "_analysis_id")
                analysis = self.get_analysis(capture_id, revision)
                prefix = "captures/" + str(number + 1)
                files[prefix + "/capture.json"] = self.get_raw_bytes(capture_id)
                files[prefix + "/policy.json"] = canonical_bytes(analysis["policy"])
                files[prefix + "/analysis.json"] = canonical_bytes(analysis)
                files[prefix + "/report.html"] = render_report(analysis, comparison).encode("utf-8")
                captures.append({"run_id": capture_id, "path": prefix + "/capture.json",
                                 "policy_path": prefix + "/policy.json",
                                 "analysis_path": prefix + "/analysis.json"})
            if comparison:
                files["comparison.json"] = canonical_bytes(comparison)
            files["README.txt"] = ("IPC Casebook portable evidence bundle v1\n\n"
                "Import this ZIP in the app or use: python -m ipc_casebook replay bundle.zip\n"
                "The importer validates all member SHA-256 digests and recomputes analyses from original captures.\n"
                "Digests detect accidental changes; they are not signatures or independent proof of provenance.\n"
                "Source kinds remain attached to each capture. Synthetic examples are not QNX runtime evidence.\n"
                "No native execution verification is inferred from a successful replay.\n").encode("utf-8")
            manifest = {"schema_version": "casebook.bundle.v1", "primary_run_id": run_id,
                        "captures": captures,
                        "comparison": {"baseline_run_id": comparison["baseline_run_id"],
                                       "candidate_run_id": comparison["candidate_run_id"],
                                       "policy": comparison.get("policy", {})} if comparison else None,
                        "files": {name: digest(content) for name, content in sorted(files.items())}}
            files["bundle.json"] = canonical_bytes(manifest)
            data, excessive = _write_bundle(files)
            if excessive:
                data, _ = _write_bundle(files, uncompressed=excessive)
            if len(data) > MAX_IMPORT_BYTES:
                raise StorageError("Export exceeds the replay import size limit.")
            # Every export must also satisfy this release's own replay boundaries.
            read_bundle(data)
            export_id = digest(data)
            _write(self._root / "exports" / (export_id + ".zip"), data)
            return {"export_id": export_id, "download_url": "/api/v1/exports/" + export_id + "/download",
                    "sha256": export_id, "bytes": len(data)}

    def get_export(self, export_id):
        if not isinstance(export_id, str) or len(export_id) != 64 or any(c not in "0123456789abcdef" for c in export_id):
            raise KeyError("Export not found.")
        path = self._root / "exports" / (export_id + ".zip")
        if not path.is_file():
            raise KeyError("Export not found.")
        data = path.read_bytes()
        if digest(data) != export_id:
            raise StorageError("Stored export failed integrity verification.")
        return data

    def import_bundle(self, data):
        manifest, parsed = read_bundle(data)
        # Preflight every capture before any persistence, including conflicting IDs.
        with self.lock:
            seen = set()
            checked = {}
            for capture, policy, _ in parsed:
                raw_canonical = canonical_bytes(capture)
                if len(raw_canonical) > MAX_IMPORT_BYTES:
                    raise StorageError("Capture exceeds the import limit.")
                analysis = analyze_capture(copy.deepcopy(capture), copy.deepcopy(policy))
                if len(canonical_bytes(analysis)) > MAX_EXPANDED_BYTES:
                    raise StorageError("Derived analysis exceeds 100 MiB. Split the capture into smaller complete runs.")
                run_id = analysis["run_id"]
                if run_id in seen:
                    raise StorageError("Duplicate capture ID in bundle.")
                seen.add(run_id)
                checked[run_id] = analysis
                if (self._run_dir(run_id) / "metadata.json").exists():
                    if self._metadata(run_id)["capture_digest"] != digest(canonical_bytes(capture)):
                        raise StorageError("A bundle run ID conflicts with existing immutable evidence.")
            pairing = manifest.get("comparison")
            if pairing:
                comparison = compare_analyses(checked[pairing["baseline_run_id"]], checked[pairing["candidate_run_id"]], pairing.get("policy"))
                if len(canonical_bytes(comparison)) > MAX_EXPANDED_BYTES:
                    raise StorageError("Derived comparison exceeds 100 MiB. Reduce redundant metadata or split the experiment into smaller complete runs.")
            results = [self.import_capture(capture, policy, raw) for capture, policy, raw in parsed]
            result = next(item for item in results if item["run_id"] == manifest["primary_run_id"])
            if pairing:
                if not isinstance(pairing, dict) or not {pairing.get("baseline_run_id"), pairing.get("candidate_run_id")} <= seen:
                    raise StorageError("Bundle comparison refers to unavailable captures.")
                comparison = self.compare(pairing["baseline_run_id"], pairing["candidate_run_id"], pairing.get("policy"))
                result["comparison_id"] = comparison["comparison_id"]
            result["replayed"] = True
            result["imported_run_ids"] = [item["run_id"] for item in results]
            return result
