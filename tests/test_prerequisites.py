import unittest
from unittest.mock import patch

from fastapi import HTTPException

import app


class PrerequisiteEndpointTests(unittest.TestCase):
    @patch("app.read_binary_version", return_value="5.8.1")
    def test_verifies_selected_custom_executable(self, read_version) -> None:
        result = app.verify_igir_prerequisites(
            app.PrerequisitePayload(executable=r"C:\tools\igir.exe")
        )

        self.assertEqual(
            result,
            {"ready": True, "version": "5.8.1", "source": "eseguibile personalizzato"},
        )
        read_version.assert_called_once_with(r"C:\tools\igir.exe")

    @patch("app.read_npx_version", return_value="5.8.1")
    def test_verifies_igir_through_npx_when_no_binary_is_selected(self, read_version) -> None:
        result = app.verify_igir_prerequisites(app.PrerequisitePayload())

        self.assertEqual(result, {"ready": True, "version": "5.8.1", "source": "npx"})
        read_version.assert_called_once_with()

    @patch("app.read_npx_version", side_effect=RuntimeError("npx non trovato"))
    def test_does_not_unlock_when_npx_verification_fails(self, read_version) -> None:
        with self.assertRaises(HTTPException) as raised:
            app.verify_igir_prerequisites(app.PrerequisitePayload())

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("npx non trovato", raised.exception.detail)
        read_version.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
