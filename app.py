"""Hosted entrypoint for the Crema IDE.

Vercel loads the top-level ``app`` WSGI callable. The package lives in
``src/``, which is on the path even before an editable install.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir():
    src = str(_SRC)
    if src not in sys.path:
        sys.path.insert(0, src)

from crema.server import app as app  # noqa: E402
