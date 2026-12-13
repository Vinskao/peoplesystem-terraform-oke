"""Tests for fit-character.  Run: python -m unittest scripts/test_fit_character.py"""
import importlib.util
import os
import pathlib
import tempfile
import unittest

import numpy as np
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fit_character", HERE / "fit_character.py")
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)

CHAR_DIR = pathlib.Path(os.environ.get("CHARACTERS_DIR", pathlib.Path.home() / "Pictures/images/characters"))


class TargetMath(unittest.TestCase):
    def test_shoe_delta_adjusts_eye_line_without_changing_head_target(self):
        for delta in (-1.5, 0, 2):
            with self.subTest(delta=delta):
                target = round(21.17 * (160 + delta) + 189)
                plan = fc.plan(125, 100, 100 + target / 2, 160, shoe_delta_cm=delta)
                self.assertEqual(plan["target_eye_feet_px"], target)
                self.assertEqual(plan["target_head_px"], 250)
                self.assertEqual(fc.target_eye_y(160, delta), fc.FEET_Y - target)

    def test_nonfinite_shoe_delta_is_rejected(self):
        with self.assertRaises(fc.FitError):
            fc.target_eye_feet(160, float("nan"))

    def test_shoe_delta_out_of_range_is_rejected(self):
        for delta in (-15.1, 15.1, 50):
            with self.subTest(delta=delta), self.assertRaises(fc.FitError):
                fc.target_eye_feet(160, delta)

    def test_shoe_delta_record_is_reused(self):
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d)
            self.assertEqual(fc.resolve_shoe_delta(out, "甲", None), (0.0, "default"))
            fc.save_shoe_delta(out, "甲", 160, 2.5)
            self.assertEqual(fc.resolve_shoe_delta(out, "甲", None), (2.5, "record"))
            self.assertEqual(fc.resolve_shoe_delta(out, "甲", -1.0), (-1.0, "arg"))
            # records must not sit in the first level: push-people uploads that
            self.assertEqual(list(out.glob("*.*")), [])

    def test_eye_line_from_height(self):
        # spec: eye line -> feet = 21.17 * cm + 189  (87 characters, corr 0.995)
        self.assertEqual(fc.target_eye_feet(177), round(21.17 * 177 + 189))
        self.assertEqual(fc.target_eye_y(177), fc.FEET_Y - fc.target_eye_feet(177))

    def test_too_tall_for_canvas_is_rejected(self):
        with self.assertRaises(fc.FitError):
            fc.target_eye_y(300)

    def test_head_target_follows_height(self):
        # spec: eye line -> chin = 0.513 * cm + 168; taller characters have bigger heads
        self.assertEqual(fc.target_head(158), round(0.513 * 158 + 168))
        self.assertLess(fc.target_head(158), fc.target_head(222))

    def test_plan_scales_to_sheet_height(self):
        target = fc.target_eye_feet(177)
        head = fc.target_head(177)
        # eye->feet is half the target => scale 2; eye->chin head/2 -> head = on target
        p = fc.plan(eye_chin=head / 2, eye_y=100, feet=100 + target / 2, height_cm=177)
        self.assertAlmostEqual(p["scale"], 2.0, places=3)
        self.assertEqual(p["head_diff_px"], 0)
        self.assertTrue(p["ok"])

    def test_first_attempts_are_rejected_in_px(self):
        t = fc.target_eye_feet(163)
        big = fc.plan(eye_chin=280, eye_y=0, feet=t, height_cm=163)     # 許雅涵 first try
        self.assertFalse(big["ok"])
        self.assertEqual(big["head_diff_px"], 280 - fc.target_head(163))
        t = fc.target_eye_feet(158)
        small = fc.plan(eye_chin=230, eye_y=0, feet=t, height_cm=158)   # 李宇晴 first try
        self.assertFalse(small["ok"])
        self.assertLess(small["head_diff_px"], 0)
        self.assertTrue(fc.plan(eye_chin=fc.target_head(158) + 1, eye_y=0, feet=t, height_cm=158)["ok"])
        self.assertFalse(fc.plan(eye_chin=fc.target_head(158) + 3, eye_y=0, feet=t, height_cm=158)["ok"])


class BackgroundKey(unittest.TestCase):
    def test_solid_background_becomes_transparent(self):
        a = np.zeros((40, 30, 4), np.uint8)
        a[...] = (10, 200, 10, 255)
        a[10:30, 10:20] = (200, 50, 50, 255)
        out = fc.ensure_transparent(Image.fromarray(a, "RGBA"))
        arr = np.asarray(out)
        self.assertEqual(arr[0, 0, 3], 0)
        self.assertEqual(arr[20, 15, 3], 255)

    def test_already_transparent_untouched(self):
        a = np.zeros((10, 10, 4), np.uint8)
        a[3:7, 3:7] = (1, 2, 3, 255)
        out = np.asarray(fc.ensure_transparent(Image.fromarray(a, "RGBA")))
        self.assertTrue((out == a).all())


@unittest.skipUnless((CHAR_DIR / "Hitomi.png").exists(), "needs local character images")
class RealCharacter(unittest.TestCase):
    def test_standard_character_refits_on_spec(self):
        # Hitomi (214 cm): refitting her own image keeps feet, eye line and size on spec.
        res = fc.fit(Image.open(CHAR_DIR / "Hitomi.png"), height_cm=214)
        rep = res["report"]
        self.assertTrue(rep["ok"], rep)
        self.assertLessEqual(abs(rep["head_diff_px"]), fc.HEAD_TOLERANCE_PX)
        img = res["image"]
        self.assertEqual(img.size, (fc.CANVAS_W, fc.CANVAS_H))
        alpha = np.asarray(img.getchannel("A")) > 32
        self.assertLess(abs(np.where(alpha.any(1))[0][-1] - fc.FEET_Y), 8)
        self.assertEqual(img.getchannel("A").getpixel((0, 0)), 0)
        self.assertLess(abs(rep["eye_y"] - fc.target_eye_y(214)), 4)

    def test_hood_does_not_count_as_height(self):
        # Adding a tall block above the head (hood/hat) must not change the eye line placement.
        src = Image.open(CHAR_DIR / "Hitomi.png").convert("RGBA")
        hat = src.copy()
        a = np.asarray(hat).copy()
        rows = np.where((a[..., 3] > 32).any(1))[0]
        cols = np.where((a[..., 3] > 32)[rows[0] + 5])[0]
        a[max(rows[0] - 300, 0):rows[0] + 5, cols[0]:cols[-1] + 1] = (20, 20, 20, 255)
        hat = Image.fromarray(a, "RGBA")
        e1 = fc.fit(src, 214)["report"]["eye_y"]
        e2 = fc.fit(hat, 214)["report"]["eye_y"]
        self.assertLess(abs(e1 - e2), 4)


    def test_oversized_head_is_corrected_exactly(self):
        # 許雅涵's first cut-out had a head 28 px too big for 163 cm; the script must fix it itself.
        cut = pathlib.Path(os.environ.get("HSU_CUT", ""))
        if not cut.is_file():
            self.skipTest("set HSU_CUT to the cut-out image")
        rep = fc.fit(Image.open(cut), 163)["report"]
        self.assertGreater(rep["head_px_before"], fc.target_head(163) + 10)
        self.assertLessEqual(abs(rep["head_diff_px"]), fc.HEAD_TOLERANCE_PX)
        self.assertLess(rep["head_resized"], 1)


if __name__ == "__main__":
    unittest.main()
