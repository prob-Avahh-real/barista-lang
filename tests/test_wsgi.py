"""The hosted WSGI app serves the same IDE as `crema serve`."""

import ast
import io
import json
from pathlib import Path

from crema import __version__
from crema.paths import recipes_dir
from crema.server import app

ESPRESSO = (recipes_dir() / "espresso.brew").read_text(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[1]


def call(method, path, body=b""):
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    chunks = app(
        {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
        },
        start_response,
    )
    return captured, b"".join(chunks)


def test_health_reports_a_version():
    meta, body = call("GET", "/api/health")
    assert meta["status"].startswith("200")
    payload = json.loads(body)
    assert payload["ok"] is True
    assert payload["version"] == __version__


def test_index_is_the_ide():
    meta, body = call("GET", "/")
    assert meta["status"].startswith("200")
    text = body.decode()
    assert "Crema" in text
    assert 'data-showcase="espresso"' in text


def test_check_rejects_mixed_units():
    meta, body = call(
        "POST",
        "/api/check",
        json.dumps({"code": "let bad = 18g + 93C\nrecipe never() { serve \"x\" }\n"}).encode(),
    )
    assert meta["status"].startswith("200")
    payload = json.loads(body)
    assert payload["ok"] is False
    assert any("cannot add" in item["message"] for item in payload["diagnostics"])


def test_run_espresso():
    meta, body = call(
        "POST",
        "/api/run",
        json.dumps({"code": ESPRESSO, "seed": 7}).encode(),
    )
    assert meta["status"].startswith("200")
    payload = json.loads(body)
    assert payload["ok"] is True
    assert payload["trace"]["metrics"]["shot"]["yield_g"] == 36


def test_vercel_entrypoint_points_at_app():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'entrypoint = "app:app"' in text
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    exported = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in {"app", "application"}:
            exported.append(node.name)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                exported.append(alias.asname or alias.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {"app", "application"}:
                    exported.append(target.id)
    assert "app" in exported
