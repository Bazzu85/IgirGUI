"""Igir npm release checks and the npx-managed update command."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from urllib.request import Request, urlopen


REGISTRY_URL = "https://registry.npmjs.org/igir/latest"
NODE_DOWNLOAD_URL = "https://nodejs.org/en/download"
VERSION_PATTERN = re.compile(
    r"(?<![0-9A-Za-z])v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)(?![0-9A-Za-z.-])"
)


def fetch_latest_version(timeout: float = 10) -> str:
    request = Request(REGISTRY_URL, headers={"Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    version = payload.get("version") if isinstance(payload, dict) else None
    if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
        raise ValueError("Il registro npm ha restituito una versione Igir non valida.")
    return version


def _read_version_command(command: list[str], timeout: float) -> str:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        shell=False,
    )
    if result.returncode != 0:
        detail = next(
            (line.strip() for line in result.stderr.splitlines() if line.strip()),
            "",
        )
        if not detail:
            detail = next(
                (line.strip() for line in result.stdout.splitlines() if line.strip()),
                "",
            )
        suffix = f": {detail[:240]}" if detail else ""
        raise RuntimeError(f"Igir ha restituito il codice {result.returncode}{suffix}.")
    output = "\n".join(part for part in (result.stdout, result.stderr) if part).strip()
    match = VERSION_PATTERN.search(output)
    if not match:
        raise ValueError("Non è stato possibile riconoscere la versione nell'output di Igir.")
    return match.group(1)


def read_binary_version(executable: str, timeout: float = 10) -> str:
    return _read_version_command([executable, "--help"], timeout)


def compare_versions(current: str | None, latest: str) -> bool | None:
    """Return whether an update is available, or None when current is unknown."""
    if current is None:
        return None
    current_match = VERSION_PATTERN.fullmatch(current)
    latest_match = VERSION_PATTERN.fullmatch(latest)
    if not current_match or not latest_match:
        raise ValueError("Formato versione Igir non valido.")

    def parts(match: re.Match[str]) -> tuple[tuple[int, int, int], tuple[str, ...] | None]:
        value = match.group(1).split("-", maxsplit=1)
        core = tuple(int(component) for component in value[0].split("."))
        prerelease = tuple(value[1].split(".")) if len(value) == 2 else None
        return (core[0], core[1], core[2]), prerelease

    current_core, current_pre = parts(current_match)
    latest_core, latest_pre = parts(latest_match)
    if current_core != latest_core:
        return current_core < latest_core
    if current_pre is None:
        return False
    if latest_pre is None:
        return True

    for current_part, latest_part in zip(current_pre, latest_pre):
        if current_part == latest_part:
            continue
        current_numeric = current_part.isdigit()
        latest_numeric = latest_part.isdigit()
        if current_numeric and latest_numeric:
            return int(current_part) < int(latest_part)
        if current_numeric != latest_numeric:
            return current_numeric
        return current_part < latest_part
    return len(current_pre) < len(latest_pre)


def npx_update_command() -> list[str]:
    return ["npx", "--yes", "igir@latest", "--help"]


def node_runtime_status() -> dict[str, str | bool | None]:
    node = shutil.which("node")
    npx = shutil.which("npx.cmd") if os.name == "nt" else None
    npx = npx or shutil.which("npx")
    return {
        "available": bool(node and npx),
        "node": node,
        "npx": npx,
        "downloadUrl": NODE_DOWNLOAD_URL,
    }


def resolve_npx() -> str:
    runtime = node_runtime_status()
    if not runtime["available"]:
        raise RuntimeError(
            "Node.js/npm non è disponibile (comando npx non trovato). "
            f"Installa Node.js LTS da {NODE_DOWNLOAD_URL}, poi chiudi e riapri Igir GUI. "
            "In alternativa, seleziona un eseguibile Igir nel campo Eseguibile Igir."
        )
    npx = runtime["npx"]
    if not isinstance(npx, str):
        raise RuntimeError("Il comando npx non è disponibile nel PATH.")
    return npx


def read_npx_version(timeout: float = 180) -> str:
    return _read_version_command(
        [resolve_npx(), "--yes", "igir@latest", "--help"],
        timeout,
    )
