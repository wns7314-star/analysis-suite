"""#277-2: 후보·값 검토의 ‘원본 미리보기 · 검출 위치’를 휠로 확대·축소하고 끌어 옮긴다."""
from __future__ import annotations

import gc
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageTk

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE / "modules" / "ocr")]
import display_measurement_automator_v2 as gui  # noqa: E402
from measurement_ocr_v2 import Box, ImageScanResult, MeasurementDetection  # noqa: E402


class PreviewZoom277(unittest.TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        results = []
        for k in range(2):
            pixels = np.random.default_rng(k).integers(0, 255, (60, 80, 3), dtype=np.uint8)
            path = Path(temp.name) / f"T_{k + 1}.png"
            Image.fromarray(pixels).resize((800, 600), Image.Resampling.NEAREST).save(path)
            found = [MeasurementDetection(detection_id=f"M{n}", box=Box(x, y, 60, 30), image_width=800, image_height=600,
                                          order=n, value_text=str(n), unit="nm", point_name=f"P{n}", raw_text=str(n),
                                          confidence=.9, source_mode="x")
                     for n, (x, y) in enumerate(((40, 40), (700, 540)), 1)]
            results.append(ImageScanResult(path=path, sample_id="T", image_index=k + 1, image_width=800, image_height=600, detections=found))
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.d = gui.ReviewDialog.__new__(gui.ReviewDialog)
        with patch.object(tk.Toplevel, "wait_window", lambda *_a: None), patch.object(tk.Misc, "wait_window", lambda *_a: None), \
                patch.object(tk.Misc, "grab_set", lambda *_a: None):
            self.d.__init__(self.root, results, None)
        self.settle()

    def settle(self):
        for _ in range(4):
            self.root.update_idletasks()
            self.root.update()

    def screen(self, x, y):
        scale, ox, oy = self.d._preview_map
        return ox + x * scale, oy + y * scale

    def wheel(self, up, x, y):
        c = self.d.canvas
        if c.tk.call("tk", "windowingsystem") == "x11":
            c.event_generate("<Button-4>" if up else "<Button-5>", x=round(x), y=round(y))
        else:
            c.event_generate("<MouseWheel>", delta=120 if up else -120, x=round(x), y=round(y))
        self.settle()

    def test_the_wheel_enlarges_the_place_under_the_pointer_and_comes_back(self):
        whole = self.d._preview_map
        x, y = map(round, self.screen(305, 255))
        before = (x - whole[1]) / whole[0], (y - whole[2]) / whole[0]
        for _ in range(8):
            self.wheel(True, x, y)
        scale, ox, oy = self.d._preview_map
        self.assertGreater(scale / whole[0], 4)
        self.assertAlmostEqual((x - ox) / scale, before[0], delta=.01)
        self.assertAlmostEqual((y - oy) / scale, before[1], delta=.01)
        shown = ImageTk.getimage(self.d._photo).convert("RGB")      # the picture drawn is that place, not only the numbers
        with Image.open(self.d.results[0].path) as source:
            self.assertLess(np.abs(np.subtract(shown.getpixel((round(x - max(0, ox)), round(y - max(0, oy)))), source.getpixel(tuple(map(int, before))), dtype=int)).max(), 40)
        for _ in range(12):
            self.wheel(False, x, y)
        for got, want in zip(self.d._preview_map, whole):
            self.assertAlmostEqual(got, want, places=6)             # never smaller than the whole picture

    def test_boxes_are_clicked_where_they_are_drawn_while_zoomed(self):
        x, y = self.screen(70, 55)
        for _ in range(6):
            self.wheel(True, x, y)
        self.d._canvas_click(SimpleNamespace(x=x, y=y))
        self.settle()
        self.assertEqual(self.d.current_detection_index, 0)

    def test_dragging_moves_and_a_trembling_click_does_not(self):
        x, y = self.screen(400, 300)
        for _ in range(6):
            self.wheel(True, x, y)
        start = self.d._preview_map
        self.d._preview_press(SimpleNamespace(x=100, y=100))
        self.d._preview_drag(SimpleNamespace(x=102, y=101))
        self.assertEqual(self.d._preview_map, start)
        self.d._preview_drag(SimpleNamespace(x=70, y=80))
        self.assertAlmostEqual(self.d._preview_map[1], start[1] - 30, places=6)
        self.assertAlmostEqual(self.d._preview_map[2], start[2] - 20, places=6)
        self.d._preview_drag(SimpleNamespace(x=9000, y=9000))       # never out of sight
        w, h = self.d._preview_size()
        self.assertLessEqual(self.d._preview_map[1], w / 2)
        self.assertLessEqual(self.d._preview_map[2], h / 2)

    def test_a_value_picked_in_the_list_comes_into_view_and_a_new_image_starts_whole(self):
        whole = self.d._preview_map
        x, y = self.screen(70, 55)
        for _ in range(9):
            self.wheel(True, x, y)
        self.d.detection_tree.selection_set("1")
        self.settle()
        sx, sy = self.screen(730, 555)
        w, h = self.d._preview_size()
        self.assertTrue(0 <= sx <= w and 0 <= sy <= h, (sx, sy, w, h))
        self.d.image_tree.focus("1")
        self.d.image_tree.selection_set("1")
        self.settle()
        self.assertEqual(self.d.current_result_index, 1)
        self.assertEqual(self.d._preview_map, whole)
        self.wheel(True, x, y)
        self.d._preview_whole()
        self.assertEqual(self.d._preview_map, whole)


if __name__ == "__main__":
    unittest.main(verbosity=2)
