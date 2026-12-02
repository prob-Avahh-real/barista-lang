#!/usr/bin/env python3
"""Render docs/DELIVERY.md into the two printable delivery formats.

    .venv/bin/python tools/build_delivery_docs.py

Requires the `docs` extra (Markdown + python-docx) and Chrome for PDF
printing. PDF and DOCX share docs/DELIVERY.md as the single source.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import markdown
except ImportError:  # pragma: no cover - environment guard
    sys.exit("missing dependency: pip install -e '.[docs]'")

from md_to_docx import build as build_docx

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "DELIVERY.md"
DOCS = ROOT / "docs"
HTML = DOCS / ".delivery-render.html"
PDF = DOCS / "Crema-交付说明.pdf"
DOCX = DOCS / "Crema-交付说明.docx"
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

CSS = """
@page { size: A4; margin: 17mm 15mm 16mm; }
* { box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC",
    "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  font-size: 10.5pt;
  line-height: 1.68;
  color: #241c17;
  margin: 0;
}
h1 {
  font-size: 23pt;
  letter-spacing: 0.01em;
  margin: 0 0 4px;
  padding-bottom: 8px;
  border-bottom: 3px solid #c97a3e;
}
h2 {
  font-size: 14pt;
  color: #8a4b1f;
  margin: 24px 0 8px;
  padding-left: 8px;
  border-left: 3px solid #e3a45f;
  page-break-after: avoid;
}
h3 { font-size: 11.5pt; color: #6b3b1a; margin: 16px 0 6px; page-break-after: avoid; }
p { margin: 6px 0 10px; }
ul, ol { margin: 6px 0 12px; padding-left: 22px; }
li { margin: 3px 0; }
a { color: #a0551f; text-decoration: none; }
strong { color: #1d1511; }
hr { border: 0; border-top: 1px solid #e2d3c2; margin: 18px 0; }
blockquote {
  margin: 10px 0;
  padding: 8px 12px;
  background: #fbf4ea;
  border-left: 3px solid #e3a45f;
  color: #6b5443;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 8px 0 16px;
  font-size: 9pt;
  page-break-inside: avoid;
}
th {
  background: #f3e7d8;
  color: #4a2f1e;
  text-align: left;
  font-weight: 600;
}
th, td {
  border: 1px solid #ddcbb7;
  padding: 5px 7px;
  vertical-align: top;
}
th:first-child, td:first-child { min-width: 84px; }
th:last-child, td:last-child { white-space: nowrap; }
tr:nth-child(even) td { background: #fcf9f4; }
code {
  font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
  font-size: 8.8pt;
  background: #f4ece2;
  color: #6d3410;
  padding: 1px 4px;
  border-radius: 3px;
}
pre {
  background: #241813;
  color: #f2e6d8;
  padding: 10px 12px;
  border-radius: 6px;
  font-size: 8.6pt;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  page-break-inside: avoid;
}
pre code { background: none; color: inherit; padding: 0; }
img {
  display: block;
  max-width: 100%;
  margin: 8px 0 16px;
  border: 1px solid #ddcbb7;
  border-radius: 5px;
}
h1 + p { color: #6b5443; }
"""


def render_html() -> str:
    text = SOURCE.read_text(encoding="utf-8")
    body = markdown.markdown(
        text,
        extensions=["tables", "fenced_code", "sane_lists"],
        output_format="html",
    )
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<title>Crema 交付说明</title>"
        f"<style>{CSS}</style></head><body>{body}</body></html>"
    )


def main() -> int:
    if not SOURCE.exists():
        sys.exit(f"missing {SOURCE}")
    if not CHROME.exists():
        sys.exit(f"Chrome not found at {CHROME}")

    HTML.write_text(render_html(), encoding="utf-8")
    profile = Path(tempfile.mkdtemp(prefix="crema-pdf-"))

    subprocess.run(
        [
            str(CHROME),
            "--headless=new",
            "--disable-gpu",
            f"--user-data-dir={profile}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={PDF}",
            HTML.as_uri(),
        ],
        check=True,
        capture_output=True,
    )

    build_docx(SOURCE, DOCX)

    HTML.unlink(missing_ok=True)
    for leftover in profile.glob("*"):
        if leftover.is_file():
            leftover.unlink(missing_ok=True)

    for path in (PDF, DOCX):
        print(f"{path.relative_to(ROOT)}  {path.stat().st_size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
