"""Tests for fit-character.  Run: python -m unittest scripts/test_fit_character.py"""
import importlib.util
import os
import pathlib
import unittest

import numpy as np
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fit_character", HERE / "fit_character.py")
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)

CHAR_DIR = pathlib.Path(os.environ.get("CHARACTERS_DIR", pathlib.Path.home() / "Pictures/images/characters"))


class TargetMath(unittest.TestCase):
    def test_body_px_from_height(self):
        # spec: body = 22.67 * cm + 259  (fitted on 77 existing characters)
        self.assertEqual(fc.target_body_px(177), round(22.67 * 177 + 259))
        self.assertEqual(fc.target_head_top(177), fc.FEET_Y - fc.target_body_px(177))

    def test_too_tall_for_canvas_is_rejected(self):
        with self.assertRaises(fc.FitError):
            fc.target_head_top(300)

    def test_plan_scales_to_sheet_height(self):
        # body 2136 px -> target 4272 for 177 cm => scale 2.0; face 206 -> 412 = standard head
        p = fc.plan(face_w=206, head_top=100, feet=2236, height_cm=177)
        self.assertAlmostEqual(p["scale"], 2.0, places=3)
        self.assertEqual(p["face_w_px"], fc.FACE_W)
        self.assertTrue(p["ok"])

    def test_plan_flags_oversized_head(self):
        # same body, face 260 -> 520 px after scaling = head 26% too big -> body must be longer
        p = fc.plan(face_w=260, head_top=100, feet=2236, height_cm=177)
        self.assertFalse(p["ok"])
        self.assertGreater(p["body_stretch"], 1.15)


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


@unittest.skipUnless((CHAR_DIR / "Ann.png").exists(), "needs local character images")
class RealCharacter(unittest.TestCase):
    def test_existing_character_already_fits_spec(self):
        # Ann is 177 cm in the sheet; refitting her own image must stay on spec.
        res = fc.fit(Image.open(CHAR_DIR / "Ann.png"), height_cm=177)
        self.assertTrue(res["report"]["ok"], res["report"])
        img = res["image"]
        self.assertEqual(img.size, (fc.CANVAS_W, fc.CANVAS_H))
        alpha = np.asarray(img.getchannel("A")) > 32
        bottom = np.where(alpha.any(1))[0][-1]
        self.assertLess(abs(bottom - fc.FEET_Y), 8)
        self.assertEqual(img.getchannel("A").getpixel((0, 0)), 0)
        # head top lands where the sheet height says (within detector noise)
        self.assertLess(abs(res["report"]["head_top_y"] - fc.target_head_top(177)), 8)


if __name__ == "__main__":
    unittest.main()
