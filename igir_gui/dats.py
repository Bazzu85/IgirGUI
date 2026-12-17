"""Download public DAT releases from the projects referenced by Igir."""

from __future__ import annotations

import html
import os
import re
import tempfile
import threading
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from igir_gui.logging_config import logger


TOSEC_CATALOG_URL = "https://www.tosecdev.org/downloads/category/22-datfiles"
MAME_RELEASE_URL = "https://www.mamedev.org/release.html"
REDUMP_CATALOG_URL = "https://redump.info/downloads"
NO_INTRO_DAILY_URL = "https://datomatic.no-intro.org/index.php?page=download&op=daily&s=64"
MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024
MAX_CATALOG_BYTES = 8 * 1024 * 1024
REQUEST_TIMEOUT = 30
_USER_AGENT = "IgirGUI/1.0 (DAT downloader)"


class DatDownloadError(RuntimeError):
    """Raised when a source cannot be resolved or its download is invalid."""


class _RedumpCatalogParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.systems: list[dict[str, str]] = []
        self._in_row = False
        self._in_cell = False
        self._cell_text = ""
        self._cells: list[str] = []
        self._dat_slug: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "tr":
            self._in_row = True
            self._cells = []
            self._dat_slug = None
        elif tag == "td" and self._in_row:
            self._in_cell = True
            self._cell_text = ""
        elif tag == "a" and self._in_row:
            href = attributes.get("href") or ""
            match = re.fullmatch(r"/datfile/([A-Za-z0-9-]{1,32})", href)
            if match:
                self._dat_slug = match.group(1)

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_text += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self._in_cell:
            self._cells.append(self._cell_text.strip())
            self._in_cell = False
        elif tag == "tr" and self._in_row:
            if self._dat_slug and self._cells and self._cells[0]:
                self.systems.append({"name": self._cells[0], "slug": self._dat_slug})
            self._in_row = False


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = ""

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.anchors.append((self._href, self._text.strip()))
            self._href = None
            self._text = ""


def _read_text(url: str, allowed_hosts: tuple[str, ...]) -> str:
    request = Request(url, headers={"User-Agent": _USER_AGENT})
    with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        _validate_host(response.geturl(), allowed_hosts)
        content = response.read(MAX_CATALOG_BYTES + 1)
    if len(content) > MAX_CATALOG_BYTES:
        raise DatDownloadError("La pagina della fonte DAT è troppo grande.")
    return content.decode("utf-8", errors="replace")


def _validate_host(url: str, allowed_hosts: tuple[str, ...]) -> None:
    host = (urlsplit(url).hostname or "").lower()
    if not any(host == allowed or host.endswith(f".{allowed}") for allowed in allowed_hosts):
        raise DatDownloadError(f"Reindirizzamento non consentito verso {host or 'host sconosciuto'}.")


def get_redump_systems() -> list[dict[str, str]]:
    source = _read_text(REDUMP_CATALOG_URL, ("redump.info",))
    parser = _RedumpCatalogParser()
    parser.feed(source)
    if not parser.systems:
        raise DatDownloadError("Nessun DAT Redump trovato nella pagina ufficiale.")
    return parser.systems


def _resolve_redump(system: str) -> tuple[str, str, tuple[str, ...]]:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,32}", system):
        raise DatDownloadError("Sistema Redump non valido.")
    systems = get_redump_systems()
    if not any(item["slug"] == system for item in systems):
        raise DatDownloadError("Il sistema selezionato non è presente nel catalogo Redump.")
    return (
        f"https://redump.info/datfile/{system}",
        f"Redump-{system}.zip",
        ("redump.info",),
    )


def _resolve_tosec() -> tuple[str, str, tuple[str, ...]]:
    catalog = _read_text(TOSEC_CATALOG_URL, ("tosecdev.org",))
    category_match = re.search(
        r"""href=["']([^"']*/downloads/category/\d+-\d{4}-\d{2}-\d{2})["']""",
        catalog,
        re.IGNORECASE,
    )
    if not category_match:
        raise DatDownloadError("Impossibile trovare l'ultima release DAT TOSEC.")
    release_url = urljoin(TOSEC_CATALOG_URL, html.unescape(category_match.group(1)))
    release = _read_text(release_url, ("tosecdev.org",))
    parser = _AnchorParser()
    parser.feed(release)
    for href, title in parser.anchors:
        if "dat pack" in title.lower() and "complete" in title.lower() and "download=" in href:
            return urljoin(release_url, html.unescape(href)), title, ("tosecdev.org",)
    raise DatDownloadError("Nessun archivio DAT TOSEC completo trovato nella release.")


def _resolve_mame() -> tuple[str, str, tuple[str, ...]]:
    page = _read_text(MAME_RELEASE_URL, ("mamedev.org",))
    parser = _AnchorParser()
    parser.feed(page)
    for href, title in parser.anchors:
        if re.search(r"mame\d+lx\.zip$", urlsplit(href).path, re.IGNORECASE):
            return urljoin(MAME_RELEASE_URL, html.unescape(href)), title, (
                "mamedev.org",
                "github.com",
                "githubusercontent.com",
            )
    raise DatDownloadError("Impossibile trovare l'archivio MAME ListXML ufficiale.")


def _safe_filename(value: str) -> str:
    normalized = value.replace("\\", "/").split("/")[-1].strip()
    normalized = re.sub(r"[^A-Za-z0-9._ ()-]", "_", normalized)
    if not normalized or normalized in {".", ".."} or not normalized.lower().endswith(".zip"):
        raise DatDownloadError("La fonte ha fornito un nome archivio non valido.")
    return normalized


def _response_filename(response: object, fallback: str) -> str:
    headers = getattr(response, "headers", None)
    filename = headers.get_filename() if headers is not None else None
    return _safe_filename(filename or fallback)


class DatDownloadManager:
    def __init__(
        self,
        destination: Path,
        publish: Callable[..., None],
    ) -> None:
        self.destination = destination
        self._publish = publish
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._status: dict[str, object] = {"status": "idle", "progress": 0}

    @property
    def status(self) -> dict[str, object]:
        with self._lock:
            return dict(self._status)

    def start(self, provider: str, system: str = "") -> None:
        if provider not in {"tosec", "mame", "redump"}:
            raise ValueError("Fonte DAT non supportata per il download automatico.")
        if provider == "redump" and not system:
            raise ValueError("Seleziona un sistema Redump.")
        with self._lock:
            if self._status["status"] == "running":
                raise RuntimeError("È già in corso un download DAT.")
            self._cancel.clear()
            self._status = {
                "status": "running",
                "provider": provider,
                "progress": 0,
                "message": "Risoluzione della release più recente…",
            }
        self._publish("dat_status", **self.status)
        self._thread = threading.Thread(
            target=self._run,
            args=(provider, system),
            daemon=True,
            name="igir-dat-download",
        )
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            running = self._status["status"] == "running"
            if running:
                self._cancel.set()
                self._status["message"] = "Annullamento del download…"
                status = dict(self._status)
            else:
                status = None
        if status:
            self._publish("dat_status", **status)

    def shutdown(self) -> None:
        self.stop()
        thread = self._thread
        if thread:
            thread.join(timeout=REQUEST_TIMEOUT + 2)

    def _set_status(self, **values: object) -> None:
        with self._lock:
            self._status.update(values)
            status = dict(self._status)
        self._publish("dat_status", **status)

    def _run(self, provider: str, system: str) -> None:
        try:
            if provider == "tosec":
                url, fallback, allowed_hosts = _resolve_tosec()
                directory = self.destination / "TOSEC"
                expected_extension = ".dat"
            elif provider == "mame":
                url, fallback, allowed_hosts = _resolve_mame()
                directory = self.destination / "MAME"
                expected_extension = ".xml"
            else:
                url, fallback, allowed_hosts = _resolve_redump(system)
                directory = self.destination / "Redump"
                expected_extension = ".dat"
            fallback = _safe_filename(fallback)

            if self._cancel.is_set():
                raise DatDownloadError("Download annullato.")
            directory.mkdir(parents=True, exist_ok=True)
            destination = self._download_archive(
                url,
                directory,
                fallback,
                expected_extension,
                allowed_hosts,
            )
            logger.info("DAT %s scaricato: %s", provider, destination)
            self._set_status(
                status="finished",
                progress=100,
                message=f"Salvato in {destination}",
                path=str(destination),
            )
            self._publish("log", stream="system", line=f"DAT {provider}: scaricato {destination}")
        except (OSError, ValueError, DatDownloadError, zipfile.BadZipFile) as error:
            logger.exception("Download DAT %s non riuscito", provider)
            status = "stopped" if self._cancel.is_set() else "error"
            self._set_status(status=status, message=str(error))
            self._publish("log", stream="stderr", line=f"Download DAT {provider}: {error}")

    def _download_archive(
        self,
        url: str,
        directory: Path,
        fallback: str,
        expected_extension: str,
        allowed_hosts: tuple[str, ...],
    ) -> Path:
        request = Request(url, headers={"User-Agent": _USER_AGENT})
        temporary_path: Path | None = None
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                _validate_host(response.geturl(), allowed_hosts)
                filename = _response_filename(response, fallback)
                content_length = response.headers.get("Content-Length")
                total = int(content_length) if content_length and content_length.isdigit() else None
                if total is not None and total > MAX_DOWNLOAD_BYTES:
                    raise DatDownloadError("L'archivio supera il limite di 512 MiB.")
                descriptor, name = tempfile.mkstemp(prefix=".igir-dat-", suffix=".part", dir=directory)
                temporary_path = Path(name)
                downloaded = 0
                with os.fdopen(descriptor, "wb") as output:
                    while True:
                        if self._cancel.is_set():
                            raise DatDownloadError("Download annullato.")
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        downloaded += len(chunk)
                        if downloaded > MAX_DOWNLOAD_BYTES:
                            raise DatDownloadError("L'archivio supera il limite di 512 MiB.")
                        output.write(chunk)
                        progress = min(99, int(downloaded * 100 / total)) if total else None
                        self._set_status(
                            progress=progress,
                            message=f"Download {downloaded // (1024 * 1024)} MiB",
                        )

            if self._cancel.is_set():
                raise DatDownloadError("Download annullato.")
            if not zipfile.is_zipfile(temporary_path):
                raise DatDownloadError("Il file scaricato non è un archivio ZIP valido.")
            with zipfile.ZipFile(temporary_path) as archive:
                if not any(
                    name.lower().endswith(expected_extension)
                    for name in archive.namelist()
                ):
                    raise DatDownloadError(
                        f"L'archivio non contiene file DAT {expected_extension} attesi."
                    )

            destination = directory / filename
            os.replace(temporary_path, destination)
            temporary_path = None
            return destination
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
