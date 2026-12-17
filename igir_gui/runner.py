"""Subprocess lifecycle and broadcast of Igir output to connected clients."""

from __future__ import annotations

import json
import queue
import re
import signal
import subprocess
import threading
from typing import TextIO

from igir_gui.logging_config import logger
from igir_gui.updates import resolve_npx


class ProcessRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._subscribers: set[queue.Queue[str]] = set()
        self._status = "idle"
        self._progress: int | None = None
        self._stop_requested = False

    @property
    def status(self) -> dict[str, object]:
        with self._lock:
            return {"status": self._status, "progress": self._progress}

    def subscribe(self) -> queue.Queue[str]:
        subscriber: queue.Queue[str] = queue.Queue()
        with self._lock:
            self._subscribers.add(subscriber)
            subscriber.put(self._event("status", status=self._status, progress=self._progress))
        return subscriber

    def unsubscribe(self, subscriber: queue.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard(subscriber)

    def _event(self, event_type: str, **data: object) -> str:
        return json.dumps({"type": event_type, **data}, ensure_ascii=False)

    def publish(self, event_type: str, **data: object) -> None:
        message = self._event(event_type, **data)
        with self._lock:
            subscribers = tuple(self._subscribers)
        for subscriber in subscribers:
            subscriber.put(message)

    def start(self, argv: list[str], *, quiet_stdout: bool = False) -> None:
        if argv and argv[0] == "npx":
            argv = [resolve_npx(), *argv[1:]]
        with self._lock:
            if self._status == "running":
                raise RuntimeError("È già in esecuzione un processo Igir.")
            self._status = "running"
            self._progress = 0
            self._stop_requested = False
        logger.info("Avvio processo Igir")
        logger.debug("Argomenti processo Igir: %r", argv)
        self.publish("status", **self.status)
        threading.Thread(
            target=self._run,
            args=(argv, quiet_stdout),
            daemon=True,
            name="igir-process",
        ).start()

    def _run(self, argv: list[str], quiet_stdout: bool = False) -> None:
        return_code: int | None = None
        failed_to_start = False
        try:
            process_options: dict[str, object] = {}
            creation_flags = 0
            if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
                creation_flags |= subprocess.CREATE_NEW_PROCESS_GROUP
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                creation_flags |= subprocess.CREATE_NO_WINDOW
            if creation_flags:
                process_options["creationflags"] = creation_flags
            process = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                shell=False,
                **process_options,
            )
            with self._lock:
                self._process = process
            logger.info("Processo Igir avviato (PID %s)", process.pid)

            def forward(pipe: TextIO, stream: str) -> None:
                with pipe:
                    for line in pipe:
                        text = line.rstrip("\r\n")
                        if quiet_stdout and stream == "stdout":
                            continue
                        percent = re.search(r"(?<!\d)(\d{1,3})%", text)
                        if percent:
                            with self._lock:
                                self._progress = min(100, int(percent.group(1)))
                            self.publish("status", **self.status)
                        self.publish("log", stream=stream, line=text)
                        if stream == "stderr":
                            logger.warning("Igir stderr: %s", text)
                        else:
                            logger.debug("Igir stdout: %s", text)

            assert process.stdout is not None and process.stderr is not None
            readers = [
                threading.Thread(target=forward, args=(process.stdout, "stdout"), daemon=True),
                threading.Thread(target=forward, args=(process.stderr, "stderr"), daemon=True),
            ]
            for reader in readers:
                reader.start()
            return_code = process.wait()
            for reader in readers:
                reader.join()
            if return_code == 0:
                logger.info("Processo Igir terminato correttamente")
            else:
                logger.error("Processo Igir terminato con codice %s", return_code)
        except OSError as error:
            failed_to_start = True
            logger.exception("Impossibile avviare il processo Igir")
            self.publish("log", stream="stderr", line=f"Errore avvio processo: {error}")
        finally:
            with self._lock:
                self._process = None
                if failed_to_start:
                    self._status = "error"
                elif self._stop_requested:
                    self._status = "stopped"
                else:
                    self._status = "finished" if return_code == 0 else "error"
                self._progress = 100 if return_code == 0 else self._progress
            self.publish("status", **self.status, returnCode=return_code)

    def stop(self) -> None:
        with self._lock:
            process = self._process
            if process and process.poll() is None:
                self._stop_requested = True
        if process and process.poll() is None:
            logger.warning("Richiesto arresto del processo Igir (PID %s)", process.pid)
            try:
                if hasattr(signal, "CTRL_BREAK_EVENT"):
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    process.terminate()
            except OSError:
                process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
            self.publish("log", stream="system", line="Richiesta di arresto inviata.")

    def shutdown(self) -> None:
        self.stop()
