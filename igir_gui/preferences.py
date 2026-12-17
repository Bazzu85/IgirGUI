"""Persistent local application preferences."""

from __future__ import annotations

import os
from pathlib import Path


def configuration_directory() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "IgirGUI"


def remembered_executable_file() -> Path:
    return configuration_directory() / "verified-executable.txt"


def load_remembered_executable() -> str:
    path = remembered_executable_file()
    return path.read_text(encoding="utf-8") if path.exists() else ""


def save_remembered_executable(executable: str) -> None:
    path = remembered_executable_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".txt.tmp")
    temporary.write_text(executable, encoding="utf-8")
    temporary.replace(path)
