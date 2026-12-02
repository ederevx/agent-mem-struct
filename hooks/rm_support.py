"""Shared primitives for the root-memory hook modules.

One owner for the primitives every module needs: a guarded text read, a
path-containment test, and the stable event identity hash. Nothing here
carries state.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any

# A stale staging temporary (".tmp.<pid>" in its name) from a crashed writer
# is scavenged far sooner than the real records it sits beside.
TEMP_MAX_AGE = 60 * 60

# The name an atomic write stages under: `<leaf>.tmp.<pid>`. It is reserved to
# the updater, so no commit may ever publish one.
STAGING_NAME = re.compile(r"^.+\.tmp\.\d+$")


def staging_temporary(path: Path) -> Path:
    """The temporary a write of `path` stages through."""
    return Path(path).with_name(f"{Path(path).name}.tmp.{os.getpid()}")


def is_staging_temporary(path: Path) -> bool:
    """Whether this basename is a staging temporary, not a memory leaf."""
    return bool(STAGING_NAME.match(Path(path).name))


def read_text(path: Path) -> tuple[str | None, str | None]:
    try:
        return path.read_text(encoding="utf-8"), None
    except Exception as exc:
        return None, f"{path}: {exc}"


def under(path: Path, parent: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(parent.resolve(strict=False))
        return True
    except Exception:
        return False


def safe_identity(value: Any) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "unknown"))
    return text[:160] or "unknown"
