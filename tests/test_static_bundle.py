"""The folder Grok Build serves is a copy of the IDE plus the Python package."""

import json

from crema.paths import project_root, recipes_dir, web_dir

ROOT = project_root()
PUBLIC = ROOT / "public"


def test_public_web_matches_sources():
    web = web_dir()
    missing = []
    stale = []
    for path in web.rglob("*"):
        if not path.is_file() or path.name.endswith(".test.mjs"):
            continue
        rel = path.relative_to(web)
        published = PUBLIC / rel
        if not published.is_file():
            missing.append(str(rel))
            continue
        if published.read_bytes() != path.read_bytes():
            stale.append(str(rel))
    assert not missing and not stale, (
        "public/ does not match src/crema/web. Run: npm run build\n"
        f"missing: {missing}\nstale: {stale}"
    )


def test_public_engine_matches_the_python_package():
    src = ROOT / "src" / "crema"
    names = sorted(path.name for path in src.glob("*.py") if path.name != "__main__.py")
    manifest = json.loads((PUBLIC / "engine-manifest.json").read_text(encoding="utf-8"))
    assert manifest == [f"crema/{name}" for name in names]
    for name in names:
        published = PUBLIC / "engine" / "crema" / name
        assert published.read_bytes() == (src / name).read_bytes(), name


def test_static_health_probe_does_not_pretend_to_be_the_server():
    payload = json.loads((PUBLIC / "api" / "health").read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert "version" not in payload


def test_library_json_matches_shipped_recipes():
    payload = json.loads((PUBLIC / "library.json").read_text(encoding="utf-8"))
    files = sorted(recipes_dir().glob("*.brew"))
    assert [item["name"] for item in payload["recipes"]] == [path.name for path in files]
    for item, path in zip(payload["recipes"], files, strict=True):
        assert item["code"] == path.read_text(encoding="utf-8")
        assert item["title"] == path.stem.replace("_", " ")
