"""Subprocess lifecycle and broadcast of Igir output to connected clients."""

from __future__ import annotations

import base64
import json
import os
import queue
import re
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import TextIO

from igir_gui.logging_config import logger
from igir_gui.updates import resolve_npx


def _powershell_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _powershell_invocation(argv: list[str], output_path: str) -> list[str]:
    if argv and argv[0].lower() == "npx":
        argv = [resolve_npx(), *argv[1:]]
    serialized_argv = json.dumps(argv, ensure_ascii=True)
    script = f"""
$host.UI.RawUI.WindowTitle = 'Igir GUI - Attività'
$command = ConvertFrom-Json -InputObject {_powershell_literal(serialized_argv)}
$executable = [string]$command[0]
$arguments = @($command | Select-Object -Skip 1)
$logPath = {_powershell_literal(output_path)}
$writer = [System.IO.StreamWriter]::new($logPath, $true, [System.Text.UTF8Encoding]::new($false))
function Write-ActivityLine($stream, $line) {{
    if ($stream -eq 'stderr') {{ [Console]::Error.WriteLine($line) }}
    else {{ [Console]::Out.WriteLine($line) }}
    $record = @{{ stream = $stream; line = $line }} | ConvertTo-Json -Compress
    $writer.WriteLine($record)
    $writer.Flush()
}}
try {{
    & $executable @arguments 2>&1 | ForEach-Object {{
        $stream = if ($_ -is [System.Management.Automation.ErrorRecord]) {{ 'stderr' }} else {{ 'stdout' }}
        Write-ActivityLine $stream ([string]$_)
    }}
    $exitCode = $LASTEXITCODE
}} catch {{
    Write-ActivityLine 'stderr' ([string]$_)
    $exitCode = 1
}} finally {{
    $writer.Dispose()
}}
exit $exitCode
"""
    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    return [
        "powershell.exe",
        "-NoLogo",
        "-NoProfile",
        "-EncodedCommand",
        encoded_script,
    ]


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

    def start(
        self,
        argv: list[str],
        *,
        quiet_stdout: bool = False,
        show_console: bool = False,
    ) -> None:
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
            args=(argv, quiet_stdout, show_console),
            daemon=True,
            name="igir-process",
        ).start()

    def _run(
        self,
        argv: list[str],
        quiet_stdout: bool = False,
        show_console: bool = False,
    ) -> None:
        return_code: int | None = None
        failed_to_start = False
        console_log: str | None = None
        try:
            process_options: dict[str, object] = {}
            if show_console and os.name == "nt":
                descriptor, console_log = tempfile.mkstemp(prefix="igir-gui-", suffix=".jsonl")
                os.close(descriptor)
                argv = _powershell_invocation(argv, console_log)
                process_options["creationflags"] = subprocess.CREATE_NEW_CONSOLE
                process = subprocess.Popen(argv, shell=False, **process_options)
            else:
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

            def forward_line(text: str, stream: str) -> None:
                if quiet_stdout and stream == "stdout":
                    return
                percent = re.search(r"(?<![\d.])(\d{1,3})(?:[.,]\d+)?\s*%", text)
                if percent:
                    with self._lock:
                        self._progress = min(100, int(percent.group(1)))
                    self.publish("status", **self.status)
                self.publish("log", stream=stream, line=text)
                if stream == "stderr":
                    logger.warning("Igir stderr: %s", text)
                else:
                    logger.debug("Igir stdout: %s", text)

            def forward_pipe(pipe: TextIO, stream: str) -> None:
                with pipe:
                    for line in pipe:
                        forward_line(line.rstrip("\r\n"), stream)

            def forward_console_log(path: str) -> None:
                with Path(path).open("r", encoding="utf-8") as file:
                    while True:
                        line = file.readline()
                        if line:
                            record = json.loads(line)
                            forward_line(record["line"], record["stream"])
                        elif process.poll() is not None:
                            break
                        else:
                            time.sleep(0.05)

            if console_log is not None:
                readers = [
                    threading.Thread(
                        target=forward_console_log,
                        args=(console_log,),
                        daemon=True,
                    )
                ]
            else:
                assert process.stdout is not None and process.stderr is not None
                readers = [
                    threading.Thread(target=forward_pipe, args=(process.stdout, "stdout"), daemon=True),
                    threading.Thread(target=forward_pipe, args=(process.stderr, "stderr"), daemon=True),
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
            if console_log is not None:
                try:
                    os.unlink(console_log)
                except OSError:
                    logger.exception("Impossibile rimuovere il log temporaneo della console PowerShell")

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
