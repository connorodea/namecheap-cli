from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_data_path


def default_database_path() -> Path:
    return user_data_path("ai-domain-scout", appauthor=False, ensure_exists=True) / "domains.sqlite3"


def load_env_file(path: Path | None) -> None:
    """Load a basic KEY=VALUE file without adding a runtime dependency."""

    if path is None:
        default = Path.cwd() / ".env"
        if not default.exists():
            return
        path = default
    path = path.expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Environment file does not exist: {path}")

    for raw_line in path.read_text("utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)
