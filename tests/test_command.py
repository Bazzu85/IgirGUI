import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from igir_gui.command import IgirConfig, build_command
from igir_gui.runner import ProcessRunner, _powershell_invocation
from igir_gui.updates import (
    compare_versions,
    npx_update_command,
    node_runtime_status,
    read_binary_version,
    read_npx_version,
    resolve_npx,
)


class CommandBuilderTests(unittest.TestCase):
    def test_builds_fallback_and_preserves_paths(self) -> None:
        result = build_command(IgirConfig(
            inputs=[r"D:\My ROMs"],
            dats=[r"D:\DAT files"],
            output=r"D:\output\{romm}",
            single=True,
            prefer_region="USA,EUR",
        ))

        self.assertEqual(result.argv[:3], ["npx", "igir@latest", "copy"])
        self.assertEqual(result.argv[result.argv.index("--input") + 1], r"D:\My ROMs")
        self.assertEqual(result.argv[result.argv.index("--output") + 1], r"D:\output\{romm}")
        self.assertIn("--single", result.argv)
        self.assertTrue(result.display.startswith("npx igir@latest copy"))

    @patch("app.runner.start")
    def test_run_starts_activity_in_powershell(self, start) -> None:
        import app

        result = app.run(app.ConfigPayload(inputs=["roms"], output="out"))

        self.assertEqual(result["status"], "started")
        self.assertTrue(start.call_args.kwargs["show_console"])

    def test_validation_requires_dat_for_report_and_single(self) -> None:
        with self.assertRaisesRegex(ValueError, "DAT"):
            build_command(IgirConfig(inputs=["roms"], commands=["report"]))

        with self.assertRaisesRegex(ValueError, "--single"):
            build_command(IgirConfig(inputs=["roms"], output="out", commands=["test"], single=True))

    def test_validation_rejects_archive_action_without_writer(self) -> None:
        with self.assertRaisesRegex(ValueError, "copy o move"):
            build_command(IgirConfig(inputs=["roms"], output="out", commands=["zip"]))
        with self.assertRaisesRegex(ValueError, "cartella di output"):
            build_command(IgirConfig(commands=["clean"]))

    def test_dry_run_only_adds_a_warning_not_an_igir_argument(self) -> None:
        result = build_command(IgirConfig(inputs=["roms"], output="out"), dry_run=True)

        self.assertNotIn("--dry-run", result.argv)
        self.assertTrue(any("non è stato eseguito" in warning for warning in result.warnings))

    def test_runner_streams_output_and_finishes(self) -> None:
        runner = ProcessRunner()
        subscriber = runner.subscribe()
        runner.start([
            sys.executable,
            "-c",
            "import sys; print('stdout-ready'); print('stderr-ready', file=sys.stderr)",
        ])

        deadline = time.monotonic() + 5
        while runner.status["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.02)

        self.assertEqual(runner.status["status"], "finished")
        messages = []
        while not subscriber.empty():
            messages.append(json.loads(subscriber.get_nowait()))
        self.assertTrue(any(item.get("line") == "stdout-ready" and item["stream"] == "stdout" for item in messages))
        self.assertTrue(any(item.get("line") == "stderr-ready" and item["stream"] == "stderr" for item in messages))
        runner.unsubscribe(subscriber)

    def test_runner_tracks_progress_updates_separated_by_carriage_returns(self) -> None:
        runner = ProcessRunner()
        subscriber = runner.subscribe()
        runner.start([
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('Elaborazione 12%\\rElaborazione 78%\\r'); sys.stdout.flush()",
        ])

        deadline = time.monotonic() + 5
        while runner.status["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.02)

        messages = [json.loads(subscriber.get_nowait()) for _ in range(subscriber.qsize())]
        progress = [item["progress"] for item in messages if item["type"] == "status"]
        self.assertIn(12, progress)
        self.assertIn(78, progress)
        self.assertEqual(runner.status["progress"], 100)
        runner.unsubscribe(subscriber)

    @unittest.skipUnless(os.name == "nt", "PowerShell console is only available on Windows")
    def test_powershell_invocation_streams_output_to_log_file(self) -> None:
        descriptor, output_path = tempfile.mkstemp(suffix=".jsonl")
        os.close(descriptor)
        try:
            result = subprocess.run(
                _powershell_invocation(
                    [
                        sys.executable,
                        "-c",
                        "import sys; print(sys.argv[1]); print('Igir warning', file=sys.stderr)",
                        "Igir 'test'",
                    ],
                    output_path,
                ),
                capture_output=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )

            with open(output_path, encoding="utf-8") as output_file:
                records = [json.loads(line) for line in output_file]

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Igir 'test'", result.stdout)
            self.assertIn(
                {"stream": "stdout", "line": "Igir 'test'"},
                records,
            )
            self.assertTrue(any(record["stream"] == "stderr" and "Igir warning" in record["line"] for record in records))
        finally:
            os.unlink(output_path)

    @patch("igir_gui.runner.resolve_npx", return_value=r"C:\Program Files\nodejs\npx.cmd")
    def test_powershell_invocation_uses_cmd_launcher_for_bare_npx(self, _resolve_npx) -> None:
        invocation = _powershell_invocation(["npx", "igir@latest", "copy"], r"C:\temp\output.jsonl")
        script = base64.b64decode(invocation[-1]).decode("utf-16le")
        serialized_argv = script.split("-InputObject '", 1)[1].split("'", 1)[0]

        self.assertEqual(
            json.loads(serialized_argv),
            [r"C:\Program Files\nodejs\npx.cmd", "igir@latest", "copy"],
        )

    @unittest.skipUnless(os.name == "nt", "PowerShell console is only available on Windows")
    @patch("igir_gui.runner.subprocess.Popen")
    def test_runner_opens_a_new_console_for_visible_activity(self, popen) -> None:
        popen.return_value.poll.return_value = 0
        popen.return_value.wait.return_value = 0

        ProcessRunner()._run(["igir"], show_console=True)

        self.assertEqual(
            popen.call_args.kwargs["creationflags"],
            subprocess.CREATE_NEW_CONSOLE,
        )
        self.assertEqual(popen.call_args.args[0][0], "powershell.exe")
        self.assertNotIn("stdout", popen.call_args.kwargs)

    def test_runner_can_suppress_expected_help_output(self) -> None:
        runner = ProcessRunner()
        subscriber = runner.subscribe()
        runner.start([
            sys.executable,
            "-c",
            "import sys; print('large help text'); print('important error', file=sys.stderr)",
        ], quiet_stdout=True)

        deadline = time.monotonic() + 5
        while runner.status["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.02)

        messages = []
        while not subscriber.empty():
            messages.append(json.loads(subscriber.get_nowait()))
        self.assertFalse(any(item.get("line") == "large help text" for item in messages))
        self.assertTrue(any(item.get("line") == "important error" for item in messages))
        runner.unsubscribe(subscriber)

    @patch("igir_gui.runner.subprocess.Popen")
    @patch("igir_gui.runner.subprocess.CREATE_NEW_PROCESS_GROUP", 0x00000200, create=True)
    @patch("igir_gui.runner.subprocess.CREATE_NO_WINDOW", 0x08000000, create=True)
    def test_runner_suppresses_windows_console_window(self, popen) -> None:
        popen.return_value = Mock(
            stdout=io.StringIO(),
            stderr=io.StringIO(),
            pid=123,
        )
        popen.return_value.wait.return_value = 0

        ProcessRunner()._run(["igir"])

        self.assertEqual(popen.call_args.kwargs["creationflags"], 0x08000200)

    @patch("igir_gui.updates.shutil.which", return_value=None)
    def test_runner_rejects_npx_without_node_before_starting(self, _which) -> None:
        runner = ProcessRunner()

        with self.assertRaisesRegex(RuntimeError, "Installa Node.js LTS"):
            runner.start(["npx", "igir@latest", "copy"])

        self.assertEqual(runner.status["status"], "idle")


class UpdateTests(unittest.TestCase):
    def test_comparison_handles_unknown_version_and_latest_mismatch(self) -> None:
        self.assertIsNone(compare_versions(None, "5.8.1"))
        self.assertFalse(compare_versions("5.8.1", "5.8.1"))
        self.assertTrue(compare_versions("5.8.0", "5.8.1"))
        self.assertFalse(compare_versions("5.9.0", "5.8.1"))
        self.assertTrue(compare_versions("5.8.1-beta.1", "5.8.1"))

    def test_npx_update_resolves_latest_package_without_dumping_cli_version_flag(self) -> None:
        self.assertEqual(npx_update_command(), ["npx", "--yes", "igir@latest", "--help"])

    @patch("igir_gui.updates.shutil.which")
    def test_resolve_npx_reports_missing_node_runtime(self, which) -> None:
        which.return_value = None

        with self.assertRaisesRegex(RuntimeError, "Installa Node.js LTS"):
            resolve_npx()

    @patch("igir_gui.updates.shutil.which")
    def test_resolve_npx_uses_the_installed_command_path(self, which) -> None:
        which.side_effect = [r"C:\Program Files\nodejs\node.exe", r"C:\Program Files\nodejs\npx.cmd"]

        self.assertEqual(resolve_npx(), r"C:\Program Files\nodejs\npx.cmd")

    @unittest.skipUnless(os.name == "nt", "npx.cmd launcher is Windows-specific")
    @patch("igir_gui.updates.shutil.which")
    def test_node_runtime_prefers_cmd_launcher_on_windows(self, which) -> None:
        which.side_effect = [r"C:\Program Files\nodejs\node.exe", r"C:\Program Files\nodejs\npx.cmd"]

        self.assertEqual(node_runtime_status()["npx"], r"C:\Program Files\nodejs\npx.cmd")
        self.assertEqual(
            [call.args[0] for call in which.call_args_list],
            ["node", "npx.cmd"],
        )

    @patch("igir_gui.updates.resolve_npx", return_value=r"C:\Program Files\nodejs\npx.cmd")
    @patch("igir_gui.updates.subprocess.run")
    def test_reads_igir_version_through_npx(self, run, _resolve) -> None:
        run.return_value.returncode = 0
        run.return_value.stdout = "Igir v5.8.1\n"
        run.return_value.stderr = ""

        self.assertEqual(read_npx_version(), "5.8.1")
        self.assertEqual(
            run.call_args.args[0],
            [r"C:\Program Files\nodejs\npx.cmd", "--yes", "igir@latest", "--help"],
        )

    @patch("igir_gui.updates.subprocess.run")
    def test_reads_version_from_custom_binary(self, run) -> None:
        run.return_value.returncode = 0
        run.return_value.stdout = "Igir v5.8.1\n"
        run.return_value.stderr = ""

        self.assertEqual(read_binary_version("C:\\tools\\igir.exe"), "5.8.1")
        self.assertEqual(run.call_args.args[0], ["C:\\tools\\igir.exe", "--help"])

    @patch("igir_gui.updates.subprocess.run")
    def test_version_failure_does_not_return_the_full_cli_help(self, run) -> None:
        run.return_value.returncode = 1
        run.return_value.stdout = "usage information\n" * 1000
        run.return_value.stderr = "Igir arguments are not valid"

        with self.assertRaisesRegex(RuntimeError, "Igir arguments are not valid") as raised:
            read_binary_version("igir")

        self.assertLess(len(str(raised.exception)), 300)


if __name__ == "__main__":
    unittest.main()
