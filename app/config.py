"""Zero-dependency .env loader for MigrateMate."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_env(env_path: Path | None = None, *, override: bool = False) -> bool:
    """Load key=value pairs from `.env` into `os.environ`. Returns True if file existed."""
    if os.getenv("MIGRATEMATE_SKIP_DOTENV") == "1":
        return False

    target = env_path or (PROJECT_ROOT / ".env")
    if not target.exists() or not target.is_file():
        return False

    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and (
            (value.startswith('"') and value.endswith('"'))
            or (value.startswith("'") and value.endswith("'"))
        ):
            value = value[1:-1]
        if override or not os.environ.get(key):
            os.environ[key] = value
    return True
