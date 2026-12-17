import unittest
from unittest.mock import Mock, patch

import app
import webview


class BrowseApiTests(unittest.TestCase):
    @patch("app.webview.windows")
    def test_selects_multiple_input_directories(self, windows) -> None:
        window = Mock()
        window.create_file_dialog.return_value = (r"D:\ROMs", r"E:\Incoming")
        windows.__getitem__.return_value = window

        selected = app.BrowseApi().select_paths("folder", allow_multiple=True)

        self.assertEqual(selected, [r"D:\ROMs", r"E:\Incoming"])
        window.create_file_dialog.assert_called_once_with(
            webview.FileDialog.FOLDER,
            allow_multiple=True,
            file_types=(),
        )

    @patch("app.webview.windows")
    def test_save_dialog_is_single_select_and_filters_csv(self, windows) -> None:
        window = Mock()
        window.create_file_dialog.return_value = (r"D:\reports\igir.csv",)
        windows.__getitem__.return_value = window

        selected = app.BrowseApi().select_paths("save_csv", allow_multiple=True)

        self.assertEqual(selected, [r"D:\reports\igir.csv"])
        window.create_file_dialog.assert_called_once_with(
            webview.FileDialog.SAVE,
            allow_multiple=False,
            file_types=("CSV files (*.csv)", "All files (*.*)"),
        )

    def test_rejects_unknown_dialog_mode(self) -> None:
        with self.assertRaisesRegex(ValueError, "non supportato"):
            app.BrowseApi().select_paths("unknown")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
