"""Desktop entry point and local FastAPI service for Igir GUI."""

from __future__ import annotations

import asyncio
import io
import json
import platform
import queue
import socket
import threading
import time
import zipfile
from contextlib import asynccontextmanager
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

import uvicorn
import webview
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from starlette.middleware.base import RequestResponseEndpoint

from igir_gui.command import CommandName, IgirConfig, build_command
from igir_gui.logging_config import (
    LOG_DIR,
    LOG_FILE,
    LOG_LEVELS,
    get_log_level,
    logger,
    set_log_level,
)
from igir_gui.profiles import load_profiles, save_profiles
from igir_gui.runner import ProcessRunner
from igir_gui.updates import (
    compare_versions,
    fetch_latest_version,
    npx_update_command,
    read_binary_version,
)


ROOT = Path(getattr(sys, "_MEIPASS")) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
STATIC = ROOT / "static"
ICON = ROOT / "resources" / "igir-gui.ico"
runner = ProcessRunner()


class ConfigPayload(BaseModel):
    executable: str = ""
    commands: list[CommandName] = Field(default_factory=lambda: ["copy"])
    inputs: list[str] = Field(default_factory=list)
    dats: list[str] = Field(default_factory=list)
    output: str = ""
    report_output: str = ""
    fixdat_output: str = ""
    link_mode: Literal["hardlink", "symlink", "reflink"] = "hardlink"
    dir_mirror: bool = False
    dir_dat_name: bool = False
    dir_dat_description: bool = False
    dir_letter: bool = False
    dir_game_subdir: Literal["never", "multiple", "always"] = "multiple"
    single: bool = False
    prefer_region: str = ""
    prefer_language: str = ""
    filter_region: str = ""
    filter_language: str = ""
    prefer_revision: Literal["", "older", "newer"] = ""
    prefer_verified: bool = False
    prefer_good: bool = False
    prefer_retail: bool = False
    only_retail: bool = False
    filter_regex: list[str] = Field(default_factory=list)
    filter_regex_exclude: list[str] = Field(default_factory=list)
    no_demo: bool = False
    no_beta: bool = False
    no_sample: bool = False
    no_prototype: bool = False
    no_unlicensed: bool = False
    no_bad: bool = False
    no_unverified: bool = False
    merge_roms: Literal["", "fullnonmerged", "nonmerged", "split", "merged"] = ""
    merge_discs: bool = False
    exclude_disks: bool = False
    patch_inputs: list[str] = Field(default_factory=list)
    patch_only: bool = False
    playlist_mode: Literal["multiple", "always"] = "multiple"
    playlist_extensions: str = ""
    header: str = ""
    remove_headers: str = ""
    overwrite: bool = False
    overwrite_invalid: bool = False
    clean_dry_run: bool = False
    symlink_relative: bool = False
    verbose: int = Field(default=0, ge=0, le=3)


class ProfilePayload(BaseModel):
    name: str
    config: dict[str, Any]


class UpdateRequest(BaseModel):
    executable: str = ""


class LogLevelPayload(BaseModel):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"]


def to_config(payload: ConfigPayload) -> IgirConfig:
    try:
        return IgirConfig(**payload.model_dump())
    except TypeError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    runner.shutdown()


app = FastAPI(title="Igir GUI", lifespan=lifespan)


@app.middleware("http")
async def log_http_requests(
    request: Request,
    call_next: RequestResponseEndpoint,
) -> Response:
    started_at = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Errore durante la richiesta %s %s", request.method, request.url.path)
        raise
    logger.debug(
        "Richiesta %s %s -> %d (%.1f ms)",
        request.method,
        request.url.path,
        response.status_code,
        (time.perf_counter() - started_at) * 1000,
    )
    return response


@app.get("/")
def home() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status() -> dict[str, object]:
    return runner.status


@app.post("/api/preview")
def preview(payload: ConfigPayload) -> dict[str, Any]:
    try:
        result = build_command(to_config(payload), dry_run=True)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    logger.debug("Anteprima comando generata: %s", result.display)
    return {"argv": result.argv, "command": result.display, "warnings": result.warnings}


@app.post("/api/run")
def run(payload: ConfigPayload) -> dict[str, str]:
    try:
        config = to_config(payload)
        result = build_command(config)
        logger.debug("Richiesta esecuzione Igir: %s", result.display)
        runner.start(result.argv)
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"status": "started", "command": result.display}


@app.post("/api/stop")
def stop() -> dict[str, str]:
    runner.stop()
    return {"status": "stopping"}


@app.get("/api/logging")
def logging_settings() -> dict[str, str | list[str]]:
    return {"level": get_log_level(), "levels": list(LOG_LEVELS), "file": str(LOG_FILE)}


@app.post("/api/logging")
def update_logging(payload: LogLevelPayload) -> dict[str, str]:
    previous_level = get_log_level()
    level = set_log_level(payload.level)
    logger.info("Livello log modificato da %s a %s", previous_level, level)
    return {"level": level, "file": str(LOG_FILE)}


@app.get("/api/logs/export")
def export_logs() -> Response:
    files = sorted(
        (path for path in LOG_DIR.glob(f"{LOG_FILE.name}*") if path.is_file()),
        key=lambda path: path.name,
    )
    if not files:
        raise HTTPException(status_code=404, detail="Nessun file di log disponibile.")

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, mode="w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in files:
            bundle.write(path, arcname=path.name)
        diagnostic = (
            f"Igir GUI 0.1.0\n"
            f"Python: {platform.python_version()}\n"
            f"Platform: {platform.platform()}\n"
            f"Log level: {get_log_level()}\n"
        )
        bundle.writestr("diagnostics.txt", diagnostic)
    logger.info("Creato bundle diagnostico con %d file di log", len(files))
    return Response(
        content=archive.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="igir-gui-diagnostics.zip"'},
    )


@app.post("/api/igir/update-check")
def igir_update_check(payload: UpdateRequest) -> dict[str, Any]:
    try:
        latest = fetch_latest_version()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=502, detail=f"Impossibile controllare npm: {error}") from error

    current: str | None = None
    if payload.executable.strip():
        try:
            current = read_binary_version(payload.executable.strip())
        except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=f"Impossibile leggere la versione dell'eseguibile: {error}") from error

    return {
        "latest": latest,
        "current": current,
        "updateAvailable": compare_versions(current, latest),
        "managedByNpx": not bool(payload.executable.strip()),
    }


@app.post("/api/igir/update")
def update_igir(payload: UpdateRequest) -> dict[str, str]:
    if payload.executable.strip():
        raise HTTPException(
            status_code=409,
            detail="L'eseguibile personalizzato va aggiornato manualmente. Cancella il percorso per aggiornare la versione gestita da npx.",
        )
    try:
        runner.start(npx_update_command())
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"status": "started"}


@app.get("/api/events")
async def events() -> StreamingResponse:
    subscriber = runner.subscribe()

    async def stream():
        try:
            while True:
                try:
                    message = await asyncio.to_thread(subscriber.get, True, 15)
                    yield f"data: {message}\n\n"
                except queue.Empty:
                    yield ": keep-alive\n\n"
        finally:
            runner.unsubscribe(subscriber)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/profiles")
def profiles() -> dict[str, dict[str, Any]]:
    try:
        return load_profiles()
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise HTTPException(status_code=500, detail=f"Impossibile leggere i profili: {error}") from error


@app.post("/api/profiles")
def save_profile(payload: ProfilePayload) -> dict[str, str]:
    name = payload.name.strip()
    if not name or len(name) > 80:
        raise HTTPException(status_code=422, detail="Il nome profilo deve contenere da 1 a 80 caratteri.")
    try:
        config = ConfigPayload.model_validate(payload.config).model_dump()
        all_profiles = load_profiles()
        all_profiles[name] = config
        save_profiles(all_profiles)
    except (ValidationError, OSError, json.JSONDecodeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=f"Impossibile salvare il profilo: {error}") from error
    return {"status": "saved"}


@app.delete("/api/profiles/{name}")
def delete_profile(name: str) -> dict[str, str]:
    try:
        all_profiles = load_profiles()
        if name not in all_profiles:
            raise HTTPException(status_code=404, detail="Profilo non trovato.")
        del all_profiles[name]
        save_profiles(all_profiles)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise HTTPException(status_code=500, detail=f"Impossibile eliminare il profilo: {error}") from error
    return {"status": "deleted"}


@app.get("/static/{filename}")
def static_file(filename: str) -> FileResponse:
    path = (STATIC / filename).resolve()
    if path.parent != STATIC.resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="File statico non trovato.")
    return FileResponse(path)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> None:
    logger.info("Avvio Igir GUI")
    if not ICON.is_file():
        raise FileNotFoundError(f"Icona applicazione non trovata: {ICON}")
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True, name="igir-gui-server")
    thread.start()
    url = f"http://127.0.0.1:{port}/"
    for _ in range(100):
        if server.started:
            break
        if not thread.is_alive():
            logger.critical("Il server locale non è riuscito ad avviarsi.")
            raise RuntimeError("Il server locale non è riuscito ad avviarsi.")
        time.sleep(0.05)
    else:
        server.should_exit = True
        logger.critical("Timeout durante l'avvio del server locale.")
        raise TimeoutError("Timeout durante l'avvio del server locale.")

    webview.create_window("Igir GUI — ROM Collection Manager", url, width=1280, height=860, min_size=(960, 640), resizable=True)
    try:
        logger.info("Apertura finestra desktop su http://127.0.0.1:%s/", port)
        webview.start(icon=str(ICON))
    finally:
        logger.info("Chiusura Igir GUI")
        runner.shutdown()
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
