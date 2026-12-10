"""JSON-backed user profiles."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def profile_file() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "IgirGUI" / "profiles.json"


def load_profiles() -> dict[str, dict[str, Any]]:
    path = profile_file()
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or any(not isinstance(value, dict) for value in data.values()):
        raise ValueError(f"Il file profili non contiene un oggetto JSON valido: {path}")
    return data


def save_profiles(profiles: dict[str, dict[str, Any]]) -> None:
    path = profile_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(profiles, file, ensure_ascii=False, indent=2)
        file.write("\n")
    temporary.replace(path)
