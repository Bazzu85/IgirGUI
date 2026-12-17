import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from igir_gui.preferences import load_remembered_executable, save_remembered_executable


class PreferenceTests(unittest.TestCase):
    def test_remembers_and_loads_verified_executable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch("igir_gui.preferences.configuration_directory", return_value=Path(directory)):
                self.assertEqual(load_remembered_executable(), "")

                save_remembered_executable(r"C:\tools\Igir CLI.exe")

                self.assertEqual(load_remembered_executable(), r"C:\tools\Igir CLI.exe")


if __name__ == "__main__":
    unittest.main()
