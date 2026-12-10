import io
import unittest
import zipfile

from igir_gui.logging_config import LOG_DIR, LOG_FILE, get_log_level, set_log_level


class LoggingTests(unittest.TestCase):
    def test_log_level_can_be_changed_and_restored(self) -> None:
        original = get_log_level()
        try:
            self.assertEqual(set_log_level("DEBUG"), "DEBUG")
            self.assertEqual(get_log_level(), "DEBUG")
        finally:
            set_log_level(original)

    def test_logs_are_stored_in_the_logs_directory(self) -> None:
        self.assertEqual(LOG_DIR.name, "logs")
        self.assertEqual(LOG_FILE.parent, LOG_DIR)
        self.assertTrue(LOG_DIR.exists())

    def test_diagnostic_bundle_contains_log_and_runtime_metadata(self) -> None:
        import app

        original_level = app.logging_settings()["level"]
        try:
            result = app.update_logging(app.LogLevelPayload(level="DEBUG"))
            self.assertEqual(result["level"], "DEBUG")
            self.assertEqual(app.logging_settings()["level"], "DEBUG")
        finally:
            app.update_logging(app.LogLevelPayload(level=original_level))

        response = app.export_logs()
        with zipfile.ZipFile(io.BytesIO(response.body)) as archive:
            names = archive.namelist()
        self.assertIn(LOG_FILE.name, names)
        self.assertIn("diagnostics.txt", names)


if __name__ == "__main__":
    unittest.main()
