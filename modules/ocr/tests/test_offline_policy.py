"""Offline policy and pre-scan filename checks (review 2026-12).

Background: company images must never leave the PC.  RapidOCR was once set
aside because of possible outbound connections, then adopted with bundled
local models.  These tests pin down the conditions that make that safe.
"""
from __future__ import annotations

import socket
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw, ImageFont

import measurement_ocr_v2 as ocr


class NetworkBlocked(AssertionError):
    pass


def _blocked(*_args, **_kwargs):
    raise NetworkBlocked("network access attempted during OCR")


class OnnxTelemetryTests(unittest.TestCase):
    def test_windows_telemetry_api_is_called(self) -> None:
        fake = types.SimpleNamespace(disable_telemetry_events=mock.Mock())
        with mock.patch.dict(sys.modules, {"onnxruntime": fake}):
            self.assertTrue(ocr.disable_onnxruntime_telemetry())
        fake.disable_telemetry_events.assert_called_once_with()

    def test_engine_refuses_when_telemetry_cannot_be_disabled(self) -> None:
        with mock.patch.object(ocr, "disable_onnxruntime_telemetry", return_value=False):
            with self.assertRaises(ocr.OCRUnavailableError):
                ocr.RapidOCREngine()


class OfflineOCRTests(unittest.TestCase):
    def test_ocr_reads_value_with_network_blocked(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "1-02 시료.png"
            image = Image.new("RGB", (480, 180), "#444444")
            ImageDraw.Draw(image).text(
                (45, 50), "167.5 nm", font=ImageFont.load_default(size=32), fill="white"
            )
            image.save(path)
            identity = ocr.infer_identities([path])[0]
            with mock.patch.object(socket.socket, "connect", _blocked), mock.patch.object(
                socket, "create_connection", _blocked
            ), mock.patch.object(socket, "getaddrinfo", _blocked):
                engine = ocr.RapidOCREngine()
                result = ocr.scan_image(identity, engine)
        self.assertFalse(result.error)
        self.assertIn(
            ("167.5", "nm"), [(d.value_text, d.unit) for d in result.included_detections]
        )


class IdentityWarningTests(unittest.TestCase):
    def test_clean_names_have_no_warning(self) -> None:
        identities = ocr.infer_identities(["S1_01.png", "S1_02.png", "S2_01.png", "S2_03.png"])
        self.assertEqual(ocr.identity_warnings(identities), [])

    def test_same_sample_and_number_is_reported(self) -> None:
        identities = ocr.infer_identities(["S1_01.png", "S1_1.png", "S2_01.png"])
        warnings = ocr.identity_warnings(identities)
        self.assertEqual(len(warnings), 1)
        self.assertIn("S1_01.png", warnings[0])
        self.assertIn("S1_1.png", warnings[0])

    def test_unreadable_name_is_reported(self) -> None:
        identities = ocr.infer_identities(["abc.png", "S1_01.png"])
        warnings = ocr.identity_warnings(identities)
        self.assertEqual(len(warnings), 1)
        self.assertIn("abc.png", warnings[0])


class FilenameParsingTests(unittest.TestCase):
    def test_sample_code_without_digit(self) -> None:
        cases = {
            "LotA_01.png": ("LotA", 1),
            "Ref-02.tif": ("Ref", 2),
            "Sample_A_01.png": ("Sample_A", 1),
            "Sample_1_01.png": ("Sample_1", 1),
            "S1_03.png": ("S1", 3),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                identity = ocr.infer_identities([name])[0]
                self.assertFalse(identity.inferred)
                self.assertEqual((identity.sample_id, identity.image_index), expected)

    def test_unreadable_name_still_falls_back(self) -> None:
        self.assertTrue(ocr.infer_identities(["abc.png"])[0].inferred)


class ScanConfirmationTests(unittest.TestCase):
    def test_declining_filename_warning_does_not_start_ocr(self) -> None:
        import queue
        import threading

        import display_measurement_automator_v2 as gui

        class Widget:
            def configure(self, **_kwargs: object) -> None:
                return None

        app = object.__new__(gui.MeasurementAutomatorApp)
        app.paths = [Path("S1_01.png"), Path("S1_1.png")]
        app.worker = None
        app.cancel_event = threading.Event()
        app.events = queue.Queue()
        app.root = None
        app.status_var = mock.Mock()
        app.scan_button = Widget()
        with mock.patch.object(gui.messagebox, "askyesno", return_value=False) as ask, mock.patch.object(
            gui, "scan_images"
        ) as scan:
            app._start_scan()
        ask.assert_called_once()
        self.assertIn("S1_1.png", ask.call_args.args[1])
        self.assertIsNone(app.worker)
        scan.assert_not_called()


if __name__ == "__main__":
    unittest.main()
