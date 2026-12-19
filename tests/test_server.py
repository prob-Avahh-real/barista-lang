import http.client
import json
import threading

import pytest

from crema.paths import recipes_dir
from crema.server import run_in_thread

ESPRESSO = (recipes_dir() / "espresso.brew").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def server():
    srv, thread = run_in_thread(port=0)
    port = srv.server_address[1]
    yield srv, port
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=2)


def get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, body


def post(port, path, payload):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request(
        "POST", path, body=json.dumps(payload), headers={"Content-Type": "application/json"}
    )
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, json.loads(body)


def test_health(server):
    _, port = server
    status, body = get(port, "/api/health")
    assert status == 200
    assert json.loads(body)["ok"]


def test_index_page(server):
    _, port = server
    status, body = get(port, "/")
    assert status == 200
    text = body.decode()
    assert "Crema" in text
    assert "app.js" in text
    assert 'data-showcase="espresso"' in text
    assert 'data-showcase="units"' in text
    assert 'data-showcase="safety"' in text
    assert "Espresso extraction" in text
    assert "Units as types" in text
    assert "Safety cutoff" in text


def test_showcase_sources_are_served(server):
    _, port = server
    status, body = get(port, "/showcases/manifest.json")
    assert status == 200
    payload = json.loads(body)
    assert [item["id"] for item in payload["showcases"]] == ["espresso", "units", "safety"]
    status, body = get(port, "/showcases/units.brew")
    assert status == 200
    assert b"18g + 93C" in body
    status, body = get(port, "/showcases.json")
    assert status == 200
    bundled = json.loads(body)
    units = next(item for item in bundled["showcases"] if item["id"] == "units")
    assert "18g + 93C" in units["code"]
    assert "<!doctype html>" not in units["code"].lower()
    status, body = get(port, "/showcases/safety.brew")
    assert status == 200
    assert b"14bar" in body


def test_unknown_static_file(server):
    _, port = server
    status, _ = get(port, "/nope.js")
    assert status == 404


def test_traversal_is_blocked(server):
    _, port = server
    status, _ = get(port, "/../README.md")
    assert status in (403, 404)


def test_recipes_endpoint(server):
    _, port = server
    status, body = get(port, "/api/recipes")
    payload = json.loads(body)
    assert status == 200
    names = {r["name"] for r in payload["recipes"]}
    assert "espresso.brew" in names
    assert any(r["code"].startswith("#") for r in payload["recipes"])


def test_check_endpoint_reports_errors(server):
    _, port = server
    status, payload = post(port, "/api/check", {"code": "recipe main() { log nope }"})
    assert status == 200
    assert payload["ok"] is False
    assert payload["diagnostics"][0]["severity"] == "error"


def test_check_endpoint_accepts_good_code(server):
    _, port = server
    status, payload = post(port, "/api/check", {"code": ESPRESSO})
    assert status == 200
    assert payload["ok"] is True
    assert payload["recipes"] == ["espresso"]


def test_run_endpoint(server):
    _, port = server
    status, payload = post(port, "/api/run", {"code": ESPRESSO, "seed": 3})
    assert status == 200
    assert payload["ok"] is True, payload.get("trace", {}).get("failure")
    trace = payload["trace"]
    assert trace["status"] == "ok"
    assert trace["metrics"]["shot"]["quality"] > 90
    assert trace["samples"]


def test_run_endpoint_rejects_compile_errors(server):
    _, port = server
    status, payload = post(port, "/api/run", {"code": "recipe main() { log nope }"})
    assert status == 200
    assert payload["ok"] is False
    assert payload["trace"] is None


def test_run_endpoint_parameter_override(server):
    _, port = server
    status, payload = post(
        port, "/api/run", {"code": ESPRESSO, "params": {"dose_g": "20g"}}
    )
    assert status == 200
    assert payload["ok"] is True
    assert payload["trace"]["metrics"]["shot"]["yield_g"] == pytest.approx(40, abs=0.5)


def test_missing_code_is_a_400(server):
    _, port = server
    status, payload = post(port, "/api/run", {})
    assert status == 400
    assert payload["ok"] is False


def test_bad_json_is_a_400(server):
    _, port = server
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/api/run", body="{not json", headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    assert resp.status == 400
    conn.close()
