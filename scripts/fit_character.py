#!/usr/bin/env python3
"""fit-character: normalise a standing full-body image to the TY Multiverse character spec.

Spec (measured 2026-12-10 on existing characters with face landmarks, see docs/CHARACTER_IMAGE_SPEC.md):
  canvas 3478 x 6423 transparent PNG, feet at y=6328, face centred,
  eye line -> feet = 21.17 * heightCm + 189 px   (87 characters, corr 0.995, sd 2.6 cm),
  head size (eye line -> chin) follows height exactly: 0.513 * heightCm + 168 px.
  The script resizes the head itself (smooth warp anchored at the chin) until it matches.
Shoes: --height is barefoot. --shoe-delta-cm is this shoe's effective lift minus the artwork baseline
(flat shoes with a sole of about 2.5 cm, what most existing characters wear): barefoot/socks -2.5,
flats/loafers/sandals 0, thick sneakers or boots +1 to +2, 5 cm heels +2.5, 10 cm heels +7.5.
Limit +-15. The value used is saved to _fit-record/<name>.json and reused when the option is omitted.
Hair, hoods, hats, weapons and props do not count: both rules use eye and chin landmarks.

Usage:
  python fit_character.py INPUT.png --name Aela --height 177 [--shoe-delta-cm 2.5] [--out DIR] [--force]

Exit codes: 0 written, 3 input problem (no face, bad background, head too far off, existing file).
Only the output folder's first level is uploaded by push-people; previews go to _fit-preview/.
Needs: pip install pillow numpy opencv-python mediapipe  (model downloads to ~/.cache on first run).
"""
import argparse
import json
import math
import pathlib
import shutil
import sys
import time
import urllib.request

import cv2
import numpy as np
from PIL import Image, ImageDraw

CANVAS_W, CANVAS_H = 3478, 6423
FEET_Y = 6328
HEAD_PER_CM, HEAD_OFFSET = 0.513, 168   # eye line -> chin vs heightCm (87 characters)
PX_PER_CM, PX_OFFSET = 21.17, 189   # eye line -> feet
HEAD_TOLERANCE_PX = 1      # landmark precision; the script corrects anything larger
MAX_SHOE_DELTA_CM = 15
MAX_HEAD_RESIZE = 0.25     # beyond +-25% the source image is too far off: ask for a new image
BG_PREVIEW = (71, 112, 76, 255)
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
MODEL_PATH = pathlib.Path.home() / ".cache/ty-character-fit/face_landmarker.task"


class FitError(Exception):
    pass


def target_eye_feet(height_cm, shoe_delta_cm=0.0):
    if not abs(shoe_delta_cm) <= MAX_SHOE_DELTA_CM:   # also rejects nan
        raise FitError(f"shoe delta {shoe_delta_cm:g} cm is outside +-{MAX_SHOE_DELTA_CM} cm")
    fit_height = height_cm + shoe_delta_cm
    if not math.isfinite(fit_height) or fit_height <= 0:
        raise FitError("height plus shoe delta must be finite and positive")
    return round(PX_PER_CM * fit_height + PX_OFFSET)


def _record_path(out, name):
    return pathlib.Path(out) / "_fit-record" / f"{name}.json"


def resolve_shoe_delta(out, name, arg):
    if arg is not None:
        return arg, "arg"
    path = _record_path(out, name)
    if path.exists():
        return float(json.loads(path.read_text(encoding="utf-8"))["shoe_delta_cm"]), "record"
    return 0.0, "default"


def save_shoe_delta(out, name, height_cm, shoe_delta_cm):
    path = _record_path(out, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"height_cm": height_cm, "shoe_delta_cm": shoe_delta_cm}), encoding="utf-8")


def target_head(height_cm):
    return round(HEAD_PER_CM * height_cm + HEAD_OFFSET)


def target_eye_y(height_cm, shoe_delta_cm=0.0):
    y = FEET_Y - target_eye_feet(height_cm, shoe_delta_cm)
    if y - 1.6 * target_head(height_cm) < 0:
        raise FitError(f"{height_cm} cm does not fit the canvas")
    return y


def plan(eye_chin, eye_y, feet, height_cm, shoe_delta_cm=0.0):
    """Apply the shoe correction to eye-to-ground distance only."""
    target = target_eye_feet(height_cm, shoe_delta_cm)
    scale = target / (feet - eye_y)
    head = eye_chin * scale
    want = target_head(height_cm)
    return {
        "scale": scale,
        "target_eye_feet_px": target,
        "head_px": round(head),
        "target_head_px": want,
        "head_diff_px": round(head - want),
        "ok": abs(head - want) <= HEAD_TOLERANCE_PX,
    }


def ensure_transparent(img):
    """Key out a solid background connected to the border; leave transparent images alone."""
    img = img.convert("RGBA")
    a = np.asarray(img).copy()
    h, w = a.shape[:2]
    corners = np.array([a[0, 0], a[0, w - 1], a[h - 1, 0], a[h - 1, w - 1]])
    if (corners[:, 3] < 10).any():
        return img
    rgb = a[..., :3].astype(int)
    bg = np.median(corners[:, :3], axis=0)
    if np.abs(corners[:, :3] - bg).max() > 30:
        raise FitError("background is not transparent or a single solid colour; ask for a transparent PNG")
    near = (np.abs(rgb - bg).sum(2) < 60).astype(np.uint8)
    n, labels = cv2.connectedComponents(near, connectivity=4)
    border = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])))
    mask = np.isin(labels, sorted(border - {0}))  # label 0 = non-background pixels
    a[mask, 3] = 0
    return Image.fromarray(a, "RGBA")


def _alpha(img):
    return np.asarray(img.getchannel("A")) > 32


_landmarker = None


def _detector():
    global _landmarker
    if _landmarker is None:
        import mediapipe as mp  # noqa: F401
        from mediapipe.tasks.python import BaseOptions, vision
        if not MODEL_PATH.exists():
            MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)
        opt = vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
                                           num_faces=1, min_face_detection_confidence=0.3)
        _landmarker = vision.FaceLandmarker.create_from_options(opt)
    return _landmarker


def measure(img):
    """Eye line, chin and feet (full-resolution px) of a transparent RGBA image, from face landmarks."""
    import mediapipe as mp
    A = _alpha(img)
    rows = np.where(A.sum(1) > 2)[0]
    if len(rows) == 0:
        raise FitError("image is empty")
    top, feet = int(rows[0]), int(rows[-1])
    y1 = int(top + (feet - top) * 0.35)
    cols = np.where(A[top:y1].any(0))[0]
    x0, x1 = int(cols[0]), int(cols[-1])
    crop = img.crop((x0, top, x1 + 1, y1))
    bg = Image.new("RGBA", crop.size, (255, 255, 255, 255))
    bg.alpha_composite(crop)
    sc = 1024 / max(crop.size)
    small = bg.convert("RGB").resize((max(1, round(crop.width * sc)), max(1, round(crop.height * sc))), Image.LANCZOS)
    res = _detector().detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(np.asarray(small))))
    if not res.face_landmarks:
        raise FitError("no front-facing face found; the image must be a standing, front-facing full-body figure")
    L = res.face_landmarks[0]

    def pt(i):
        return x0 + L[i].x * small.width / sc, top + L[i].y * small.height / sc
    (lx, ly), (rx, ry), (cx, cy) = pt(33), pt(263), pt(152)
    ex, ey = (lx + rx) / 2, (ly + ry) / 2
    return {"eye_x": ex, "eye_y": ey, "chin_y": cy, "eye_chin": float(np.hypot(cx - ex, cy - ey)), "feet": feet}


def resize_head(img, m, factor):
    """Scale the head by `factor` around the chin, fading smoothly to no change down the neck."""
    a = np.asarray(img).astype(np.float32)
    h, w = a.shape[:2]
    head = m["eye_chin"]
    ax, ay = m["eye_x"], m["chin_y"]                  # anchor: chin
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    # full effect above the chin within ~2 head lengths; fade out over 0.6 head below the chin
    below = np.clip((yy - ay) / (0.6 * head), 0, 1)
    side = np.clip((np.abs(xx - ax) - 1.6 * head) / (0.8 * head), 0, 1)
    wgt = (1 - below) * (1 - side)
    wgt = wgt * wgt * (3 - 2 * wgt)                   # smoothstep
    s = 1 + (factor - 1) * wgt
    mx = ax + (xx - ax) / s
    my = ay + (yy - ay) / s
    out = cv2.remap(a, mx, my, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA")


def fit(img, height_cm, shoe_delta_cm=0.0):
    eye_target = target_eye_y(height_cm, shoe_delta_cm)
    img = ensure_transparent(img)
    m = measure(img)
    p = plan(m["eye_chin"], m["eye_y"], m["feet"], height_cm, shoe_delta_cm)
    first_head = p["head_px"]
    head_resized = 1.0
    for _ in range(6):
        if p["ok"]:
            break
        f = p["target_head_px"] / (m["eye_chin"] * p["scale"])
        if abs(head_resized * f - 1) > MAX_HEAD_RESIZE:
            raise FitError(f"head is {first_head} px but {height_cm:g} cm needs {p['target_head_px']} px; "
                           f"that is too far to correct automatically, regenerate the image with a "
                           f"{'smaller' if first_head > p['target_head_px'] else 'bigger'} head")
        img = resize_head(img, m, f)
        head_resized *= f
        m = measure(img)
        p = plan(m["eye_chin"], m["eye_y"], m["feet"], height_cm, shoe_delta_cm)
    if not p["ok"]:
        raise FitError(f"could not bring the head to {p['target_head_px']} px (now {p['head_px']} px)")
    s = p["scale"]
    scaled = img.resize((max(1, round(img.width * s)), max(1, round(img.height * s))), Image.LANCZOS)
    dx = round(CANVAS_W / 2 - m["eye_x"] * s)
    dy = round(FEET_Y - m["feet"] * s)
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    canvas.alpha_composite(scaled, (max(dx, 0), max(dy, 0)), (max(-dx, 0), max(-dy, 0)))
    eye_y = round(m["eye_y"] * s + dy)
    A = _alpha(canvas)
    if A[0].any():
        raise FitError("head or hair would be cut off at the top of the canvas")
    warnings = []
    if A[:, 0].any() or A[:, -1].any():
        warnings.append("figure or prop touches the left/right edge and is cropped")
    report = dict(p, height_cm=height_cm, shoe_delta_cm=shoe_delta_cm,
                  head_px_before=first_head, head_resized=round(head_resized, 3),
                  eye_y=eye_y, target_eye_y=eye_target, feet_y=FEET_Y, warnings=warnings)
    return {"image": canvas, "report": report}


def preview(img, height_cm, shoe_delta_cm=0.0):
    bg = Image.new("RGBA", img.size, BG_PREVIEW)
    bg.alpha_composite(img)
    d = ImageDraw.Draw(bg)
    eye = target_eye_y(height_cm, shoe_delta_cm)
    for yy, c in [(eye, "yellow"), (eye + target_head(height_cm), "red"), (FEET_Y, "cyan")]:
        d.line([(0, yy), (CANVAS_W, yy)], fill=c, width=12)
    return bg.convert("RGB").resize((CANVAS_W // 4, CANVAS_H // 4), Image.LANCZOS)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--name", required=True, help="character name = output file name (sheet memberMain.name)")
    ap.add_argument("--height", type=float, required=True, help="barefoot heightCm from memberMain")
    ap.add_argument("--shoe-delta-cm", type=float,
                    help="shoe lift minus the 2.5 cm flat-shoe baseline (default: saved record, else 0)")
    ap.add_argument("--out", default=str(pathlib.Path.home() / "Pictures/images/characters"))
    ap.add_argument("--force", action="store_true", help="overwrite an existing <name>.png (old one is backed up)")
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    try:
        delta, source = resolve_shoe_delta(out, a.name, a.shoe_delta_cm)
        res = fit(Image.open(a.input), a.height, delta)
    except (FitError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 3
    rep = res["report"]
    rep["shoe_delta_source"] = source
    (out / "_fit-preview").mkdir(parents=True, exist_ok=True)
    prev = out / "_fit-preview" / f"{a.name}.jpg"
    preview(res["image"], a.height, delta).save(prev, quality=85)
    rep["preview"] = str(prev)
    target = out / f"{a.name}.png"
    if target.exists():
        if not a.force:
            rep.update(ok=False, written=None, error=f"{target.name} exists; rerun with --force to replace it")
            print(json.dumps(rep, ensure_ascii=False, indent=1))
            return 3
        bak = out / "_fit-backup"
        bak.mkdir(exist_ok=True)
        shutil.copy2(target, bak / f"{a.name}.{time.strftime('%Y%m%d-%H%M%S')}.png")
    res["image"].save(target, optimize=True)
    save_shoe_delta(out, a.name, a.height, delta)
    rep["written"] = str(target)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
