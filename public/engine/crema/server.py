"""HTTP API + static file server for the Crema browser IDE.

    crema serve --port 8765

Endpoints
    GET  /                 the IDE
    GET  /api/health       liveness + version
    GET  /api/recipes      shipped .brew programs
    POST /api/check        {code} -> diagnostics
    POST /api/run          {code, recipe?, params?, seed?} -> trace
"""

from __future__ import annotations

import json
import mimetypes
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

from . import __version__, compile_source, run_source
from .paths import recipes_dir, web_dir

MAX_BODY = 512 * 1024

mimetypes.add_type("application/manifest+json", ".webmanifest")


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def list_recipes() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    root = recipes_dir()
    if not root.exists():
        return out
    for path in sorted(root.glob("*.brew")):
        try:
            code = path.read_text(encoding="utf-8")
        except OSError:
            continue
        out.append({"name": path.name, "title": path.stem.replace("_", " "), "code": code})
    return out


JSON_TYPE = "application/json; charset=utf-8"


def _response(status: int, body: bytes, ctype: str) -> tuple[int, bytes, str]:
    return status, body, ctype


def _json_response(status: int, payload: Any) -> tuple[int, bytes, str]:
    return _response(status, _json_bytes(payload), JSON_TYPE)


def _parse_json_body(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_BODY:
        raise ValueError("request body too large")
    if not raw:
        raw = b"{}"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


def _static_response(url_path: str) -> tuple[int, bytes, str]:
    root = web_dir().resolve()
    rel = "index.html" if url_path in ("/", "") else url_path.lstrip("/")
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return _json_response(403, {"ok": False, "error": "forbidden"})
    if not target.is_file():
        return _json_response(404, {"ok": False, "error": "not found"})
    ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
        ctype += "; charset=utf-8"
    try:
        body = target.read_bytes()
    except OSError:
        return _json_response(500, {"ok": False, "error": "cannot read asset"})
    return _response(200, body, ctype)


def _run_payload(data: dict[str, Any]) -> tuple[int, bytes, str]:
    code = data.get("code")
    if not isinstance(code, str) or not code.strip():
        return _json_response(400, {"ok": False, "error": "missing `code`"})

    result = compile_source(code)
    if not result.ok:
        return _json_response(
            200,
            {
                "ok": False,
                "diagnostics": [d.to_dict() for d in result.diagnostics],
                "trace": None,
            },
        )
    recipe = data.get("recipe") or None
    if recipe is not None and not isinstance(recipe, str):
        return _json_response(400, {"ok": False, "error": "`recipe` must be a string"})
    params: dict[str, Any] = {}
    raw_params = data.get("params") or {}
    if not isinstance(raw_params, dict):
        return _json_response(400, {"ok": False, "error": "`params` must be an object"})
    try:
        from .cli import parse_param

        for name, raw in raw_params.items():
            if isinstance(raw, str):
                params[name] = parse_param(raw)
            elif isinstance(raw, bool):
                params[name] = raw
            elif isinstance(raw, (int, float)):
                from .values import Quantity

                params[name] = Quantity(float(raw))
            else:
                raise ValueError(f"unsupported parameter value for {name}")
    except Exception as exc:  # noqa: BLE001 - user input
        return _json_response(400, {"ok": False, "error": f"bad parameter: {exc}"})
    seed = data.get("seed", 7)
    if isinstance(seed, bool) or not isinstance(seed, int):
        return _json_response(400, {"ok": False, "error": "`seed` must be an integer"})
    trace = run_source(code, recipe=recipe, params=params, seed=seed)
    return _json_response(
        200,
        {
            "ok": trace["status"] == "ok",
            "diagnostics": [d.to_dict() for d in result.diagnostics],
            "trace": trace,
        },
    )


def handle_request(method: str, path: str, body: bytes = b"") -> tuple[int, bytes, str]:
    """Shared by the local server and the hosted WSGI app."""
    route = unquote(urlparse(path).path or "/")
    method = method.upper()
    if method == "GET":
        if route == "/api/health":
            return _json_response(200, {"ok": True, "version": __version__})
        if route == "/api/recipes":
            return _json_response(200, {"ok": True, "recipes": list_recipes()})
        if route.startswith("/api/"):
            return _json_response(404, {"ok": False, "error": "unknown endpoint"})
        return _static_response(route)
    if method != "POST":
        return _json_response(405, {"ok": False, "error": "method not allowed"})
    try:
        data = _parse_json_body(body)
    except ValueError as exc:
        return _json_response(400, {"ok": False, "error": str(exc)})
    code = data.get("code")
    if route == "/api/check":
        if not isinstance(code, str) or not code.strip():
            return _json_response(400, {"ok": False, "error": "missing `code`"})
        result = compile_source(code)
        return _json_response(
            200,
            {
                "ok": result.ok,
                "diagnostics": [d.to_dict() for d in result.diagnostics],
                "recipes": list(result.module.recipes) if result.module else [],
            },
        )
    if route == "/api/run":
        return _run_payload(data)
    return _json_response(404, {"ok": False, "error": "unknown endpoint"})


def app(environ: dict[str, Any], start_response: Any) -> list[bytes]:
    """WSGI entrypoint. Hosted builds load this as `app:app`."""
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        start_response(
            "400 Bad Request",
            [("Content-Type", JSON_TYPE), ("X-Content-Type-Options", "nosniff")],
        )
        return [_json_bytes({"ok": False, "error": "invalid Content-Length"})]
    if length > MAX_BODY:
        start_response(
            "413 Payload Too Large",
            [("Content-Type", JSON_TYPE), ("X-Content-Type-Options", "nosniff")],
        )
        return [_json_bytes({"ok": False, "error": "request body too large"})]
    raw = environ["wsgi.input"].read(length) if length else b""
    status, payload, ctype = handle_request(
        environ.get("REQUEST_METHOD", "GET"),
        environ.get("PATH_INFO") or "/",
        raw,
    )
    reason = "OK" if status == 200 else "Error"
    try:
        from http import HTTPStatus

        reason = HTTPStatus(status).phrase
    except ValueError:
        pass
    start_response(
        f"{status} {reason}",
        [
            ("Content-Type", ctype),
            ("Content-Length", str(len(payload))),
            ("X-Content-Type-Options", "nosniff"),
            ("Cache-Control", "no-store"),
        ],
    )
    return [payload]


class CremaHandler(BaseHTTPRequestHandler):
    server_version = f"Crema/{__version__}"
    protocol_version = "HTTP/1.1"

    # -- plumbing --------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
        if self.server.verbose:  # type: ignore[attr-defined]
            super().log_message(fmt, *args)

    def _send(self, status: int, body: bytes, ctype: str, cache: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if not cache:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        self._send(status, _json_bytes(payload), "application/json; charset=utf-8")

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("invalid Content-Length") from None
        if length > MAX_BODY:
            raise ValueError("request body too large")
        return self.rfile.read(length) if length else b""

    def _dispatch(self) -> None:
        try:
            body = self._read_body() if self.command == "POST" else b""
        except ValueError as exc:
            self._json(400, {"ok": False, "error": str(exc)})
            return
        status, payload, ctype = handle_request(self.command, self.path, body)
        self._send(status, payload, ctype)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self._dispatch()

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        self._dispatch()


class CremaServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    verbose = False

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return  # client hung up; nothing useful to report
        super().handle_error(request, client_address)


def create_server(host: str = "127.0.0.1", port: int = 8765) -> CremaServer:
    return CremaServer((host, port), CremaHandler)


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    server = create_server(host, port)
    url = f"http://{host}:{port}/"
    print(f"Crema IDE → {url}")
    print("Ctrl+C to stop")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def run_in_thread(host: str = "127.0.0.1", port: int = 0) -> tuple[CremaServer, threading.Thread]:
    server = create_server(host, port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread
