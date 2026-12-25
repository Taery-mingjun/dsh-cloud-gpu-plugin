# -*- coding: utf-8 -*-
"""Single runtime version source: the repository/product VERSION file."""
from __future__ import annotations

import re
from pathlib import Path

from core import paths

_VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)[.](0|[1-9][0-9]*)[.](0|[1-9][0-9]*)$")


def get_version() -> str:
    version_file = Path(paths.PRODUCT_ROOT) / "VERSION"
    try:
        lines = version_file.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise RuntimeError("product VERSION file is missing") from exc
    for line in lines:
        if line.startswith("VERSION="):
            value = line.split("=", 1)[1].strip()
            if _VERSION_RE.fullmatch(value):
                return value
            raise RuntimeError("product VERSION value is invalid")
    raise RuntimeError("product VERSION entry is missing")
