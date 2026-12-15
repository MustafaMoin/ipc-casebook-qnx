"""Loopback-only HTTP UI and API. Not an Internet-facing web service."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
from pathlib import Path
import secrets
import shutil
import threading
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__
from .engine import CaptureError
from .examples import get_example, list_examples
from .reports import evidence_guide, render_report
from .storage import CaseStore, StorageError, MAX_IMPORT_BYTES, canonical_bytes, parse_json

STATIC = Path(__file__).with_name("static")


class HTTPError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port, store):
        self.store = store
        self.token = secrets.token_urlsafe(32)
        self.mutation_lock = threading.RLock()
        super().__init__(("127.0.0.1", port), Handler)
        actual_port = self.server_address[1]
        self.allowed_hosts = {"127.0.0.1:" + str(actual_port), "localhost:" + str(actual_port)}
        self.allowed_origins = {"http://" + host for host in self.allowed_hosts}


class Handler(BaseHTTPRequestHandler):
    server_version = "IPC-Casebook/" + __version__
    sys_version = ""
    protocol_version = "HTTP/1.0"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, fmt, *args):
        # The local console receives only method/status, never capture data or tokens.
        return

    def _respond(self, status, body, content_type="application/json; charset=utf-8", headers=None, report=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", (
            "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'" if report else
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"))
        if headers:
            for name, value in headers.items():
                self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, value, status=200):
        self._respond(status, canonical_bytes(value))

    def _check(self, api):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in self.server.allowed_hosts:
            raise HTTPError(403, "Only the active loopback Host is accepted.")
        if len(self.path) > 4096:
            raise HTTPError(414, "Request path is too long.")
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self.server.allowed_origins:
            raise HTTPError(403, "Cross-origin requests are not accepted.")
        if api and self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            raise HTTPError(403, "API requests must originate in this local application.")

    def _authenticate(self):
        tokens = self.headers.get_all("X-Casebook-Token", [])
        if len(tokens) != 1 or not tokens[0].isascii() or not hmac.compare_digest(tokens[0], self.server.token):
            raise HTTPError(401, "Missing or expired local session token. Reload the app.")

    def _body(self):
        if self.headers.get("Transfer-Encoding"):
            raise HTTPError(400, "Chunked or ambiguous request bodies are not accepted.")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            raise HTTPError(411, "One valid Content-Length header is required.")
        length = int(lengths[0])
        if length > MAX_IMPORT_BYTES:
            raise HTTPError(413, "Import exceeds the 50 MiB request limit.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise HTTPError(400, "Incomplete request body.")
        return body

    def _object(self, body, allow_empty=False):
        if not body and allow_empty:
            return {}
        if self.headers.get_content_type() != "application/json":
            raise HTTPError(415, "Use application/json for this request.")
        value = parse_json(body)
        if not isinstance(value, dict):
            raise HTTPError(400, "Request must be a JSON object.")
        return value

    def do_GET(self):
        self._handle()

    def do_HEAD(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def do_OPTIONS(self):
        self._handle()

    def _handle(self):
        try:
            split = urlsplit(self.path)
            if split.scheme or split.netloc:
                raise HTTPError(400, "Absolute request targets are not accepted.")
            path = split.path
            api = path.startswith("/api/")
            self._check(api)
            if self.command not in ("GET", "HEAD", "POST"):
                raise HTTPError(405, "Method not supported.")
            if api:
                if path == "/api/v1/session" and self.command in ("GET", "HEAD"):
                    self._json({"token": self.server.token})
                    return
                self._authenticate()
                if self.command == "POST":
                    body = self._body()
                    with self.server.mutation_lock:
                        self._post(path, body)
                else:
                    self._get(path, parse_qs(split.query, max_num_fields=8))
            elif self.command in ("GET", "HEAD"):
                assets = {"/": ("index.html", "text/html; charset=utf-8"),
                          "/index.html": ("index.html", "text/html; charset=utf-8"),
                          "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
                          "/static/style.css": ("style.css", "text/css; charset=utf-8")}
                if path == "/favicon.ico":
                    self._respond(204, b"", "image/x-icon")
                    return
                if path not in assets:
                    raise HTTPError(404, "Page not found.")
                filename, content_type = assets[path]
                self._respond(200, (STATIC / filename).read_bytes(), content_type)
            else:
                raise HTTPError(405, "POST is available only through the local API.")
        except HTTPError as exc:
            self._json({"error": {"code": "http_" + str(exc.status), "message": exc.message}}, exc.status)
        except KeyError:
            self._json({"error": {"code": "not_found", "message": "Requested case, example, comparison or export was not found."}}, 404)
        except (CaptureError, StorageError, ValueError, TypeError, RecursionError) as exc:
            self._json({"error": {"code": "invalid_input", "message": str(exc)[:500]}}, 400)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except OSError:
            self._json({"error": {"code": "storage_error", "message": "Local storage could not complete this operation. Check the data directory and free space."}}, 500)
        except Exception:
            self._json({"error": {"code": "internal_error", "message": "The operation could not be completed. Preserve the capture and check the local diagnostics."}}, 500)

    def _get(self, path, query):
        store = self.server.store
        parts = [unquote(part) for part in path.strip("/").split("/")]
        if path == "/api/v1/health":
            self._json({"version": __version__, "mode": "local_offline",
                        "native": {"qcc_available": shutil.which("qcc") is not None, "target_verified": False,
                                   "verification_note": "Native target execution is not inferred by the host application."},
                        "limits": {"max_import_bytes": MAX_IMPORT_BYTES},
                        "storage": "local_files", "explanations": "deterministic_rules"})
        elif path == "/api/v1/examples":
            self._json({"examples": list_examples()})
        elif path == "/api/v1/runs":
            self._json({"runs": store.list_runs()})
        elif len(parts) in (4, 5) and parts[:3] == ["api", "v1", "runs"]:
            run_id = parts[3]
            action = parts[4] if len(parts) == 5 else "analysis"
            if action == "analysis":
                self._json(store.get_analysis(run_id))
            elif action == "raw":
                self._respond(200, store.get_raw_bytes(run_id))
            elif action == "events":
                try:
                    cursor = int(query.get("cursor", ["0"])[0])
                    limit = int(query.get("limit", ["100"])[0])
                except (ValueError, IndexError) as exc:
                    raise HTTPError(400, "Pagination must use integer cursor and limit.") from exc
                if cursor < 0 or limit < 1 or limit > 1000:
                    raise HTTPError(400, "Use cursor >= 0 and limit from 1 to 1000.")
                events = store.get_analysis(run_id).get("events", [])
                next_cursor = cursor + limit if cursor + limit < len(events) else None
                self._json({"events": events[cursor:cursor + limit], "next_cursor": next_cursor, "total": len(events)})
            elif action == "report":
                self._respond(200, render_report(store.get_analysis(run_id)).encode("utf-8"),
                              "text/html; charset=utf-8", report=True)
            else:
                raise HTTPError(404, "Run endpoint not found.")
        elif len(parts) == 4 and parts[:3] == ["api", "v1", "comparisons"]:
            self._json(store.get_comparison(parts[3]))
        elif len(parts) == 5 and parts[:3] == ["api", "v1", "exports"] and parts[4] == "download":
            self._respond(200, store.get_export(parts[3]), "application/zip",
                          {"Content-Disposition": 'attachment; filename="ipc-casebook-evidence.zip"'})
        else:
            raise HTTPError(404, "API endpoint not found.")

    def _post(self, path, body):
        store = self.server.store
        parts = [unquote(part) for part in path.strip("/").split("/")]
        if path == "/api/v1/imports":
            kind = self.headers.get_content_type()
            if kind == "application/json":
                self._json(store.import_capture(self._object(body), original_bytes=body), 201)
            elif kind in ("application/zip", "application/x-zip-compressed", "application/octet-stream"):
                self._json(store.import_bundle(body), 201)
            else:
                raise HTTPError(415, "Import a JSON capture or an exported evidence ZIP.")
        elif len(parts) == 5 and parts[:3] == ["api", "v1", "examples"] and parts[4] == "open":
            self._object(body, allow_empty=True)
            self._json(store.import_capture(get_example(parts[3])), 201)
        elif len(parts) == 5 and parts[:3] == ["api", "v1", "runs"]:
            value = self._object(body, allow_empty=parts[4] == "explain")
            if parts[4] == "analyses":
                self._json(store.reanalyze(parts[3], value))
            elif parts[4] == "explain":
                self._json(evidence_guide(store.get_analysis(parts[3])))
            else:
                raise HTTPError(404, "Run action not found.")
        elif path == "/api/v1/comparisons":
            value = self._object(body)
            if not value.get("baseline_run_id") or not value.get("candidate_run_id"):
                raise HTTPError(400, "Choose baseline_run_id and candidate_run_id.")
            self._json(store.compare(value["baseline_run_id"], value["candidate_run_id"], value.get("policy")), 201)
        elif path == "/api/v1/exports":
            value = self._object(body)
            if not value.get("run_id"):
                raise HTTPError(400, "Choose a run_id to export.")
            self._json(store.export(value["run_id"], value.get("comparison_id")), 201)
        else:
            raise HTTPError(404, "API endpoint not found.")


def create_server(data_dir, port=8765):
    return LocalServer(port, CaseStore(data_dir))
