import io
import tempfile
import unittest
import zipfile
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from igir_gui.dats import (
    DatDownloadError,
    DatDownloadManager,
    _RedumpCatalogParser,
    _resolve_mame,
)


class DatSourceTests(unittest.TestCase):
    def test_parses_redump_system_dat_links(self) -> None:
        parser = _RedumpCatalogParser()
        parser.feed(
            '<table><tr><td>Console X</td><td><a href="/datfile/CONSOLE-X">Datfile</a></td></tr>'
            '<tr><td>Other</td><td><a href="/cues/OTHER">Cuesheets</a></td></tr></table>'
        )

        self.assertEqual(parser.systems, [{"name": "Console X", "slug": "CONSOLE-X"}])

    @patch("igir_gui.dats._read_text")
    def test_resolves_current_mame_listxml_archive(self, read_text) -> None:
        read_text.return_value = (
            '<a href="https://github.com/mamedev/mame/releases/download/'
            'mame0289/mame0289lx.zip">mame0289lx.zip</a>'
        )

        url, filename, allowed_hosts = _resolve_mame()

        self.assertEqual(
            url,
            "https://github.com/mamedev/mame/releases/download/mame0289/mame0289lx.zip",
        )
        self.assertEqual(filename, "mame0289lx.zip")
        self.assertIn("github.com", allowed_hosts)


class DatDownloadTests(unittest.TestCase):
    def make_archive(self, member: str) -> bytes:
        result = io.BytesIO()
        with zipfile.ZipFile(result, "w") as archive:
            archive.writestr(member, "DAT content")
        return result.getvalue()

    def make_response(self, content: bytes) -> io.BytesIO:
        response = io.BytesIO(content)
        response.geturl = lambda: "https://example.test/download.zip"
        response.headers = Message()
        response.headers["Content-Disposition"] = 'attachment; filename="source.zip"'
        response.headers["Content-Length"] = str(len(content))
        response.__enter__ = lambda: response
        response.__exit__ = lambda *_: None
        return response

    @patch("igir_gui.dats.urlopen")
    def test_download_is_validated_and_atomically_saved(self, open_url) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            manager = DatDownloadManager(directory, lambda *_args, **_kwargs: None)
            open_url.return_value = self.make_response(self.make_archive("system.dat"))

            result = manager._download_archive(
                "https://example.test/download.zip",
                directory,
                "fallback.zip",
                ".dat",
                ("example.test",),
            )

            self.assertEqual(result.name, "source.zip")
            self.assertTrue(result.is_file())
            self.assertTrue(zipfile.is_zipfile(result))
            self.assertEqual(list(directory.glob("*.part")), [])

    @patch("igir_gui.dats.urlopen")
    def test_rejects_archive_without_expected_dat_and_cleans_temporary_file(self, open_url) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            manager = DatDownloadManager(directory, lambda *_args, **_kwargs: None)
            open_url.return_value = self.make_response(self.make_archive("readme.txt"))

            with self.assertRaisesRegex(DatDownloadError, "non contiene file DAT"):
                manager._download_archive(
                    "https://example.test/download.zip",
                    directory,
                    "fallback.zip",
                    ".dat",
                    ("example.test",),
                )

            self.assertEqual(list(directory.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
