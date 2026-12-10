#!/usr/bin/env python3
"""fit-character: normalise a standing full-body image to the TY Multiverse character spec.

Spec (measured 2026-12-10 on 113 existing characters, see docs/CHARACTER_IMAGE_SPEC.md):
  canvas 3478 x 6423 transparent PNG, feet at y=6328, figure centred,
  head (face width) ~412 px for everyone, checked within +-15%,
  body height (head top -> feet) = 22.67 * heightCm + 259 px.

Usage:
  python fit_character.py INPUT.png --name Aela --height 177 [--out DIR] [--force] [--allow-off-spec]

Exit codes: 0 written, 2 body proportions off spec (preview only), 3 input problem.
Only the output folder's first level is uploaded by push-people; previews go to _fit-preview/.
"""
import argparse
import json
import pathlib
import shutil
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw

CANVAS_W, CANVAS_H = 3478, 6423
FEET_Y = 6328
FACE_W = 412
HEAD_PX = 592
PX_PER_CM, PX_OFFSET = 22.67, 259
HEAD_TOLERANCE = 0.15      # existing characters: face width p10-p90 = 357-459 px
DETECT_H = 1606            # detection resolution used when the spec was measured
BG_PREVIEW = (71, 112, 76, 255)


class FitError(Exception):
    pass


def target_body_px(height_cm):
    return round(PX_PER_CM * height_cm + PX_OFFSET)


def target_head_top(height_cm):
    top = FEET_Y - target_body_px(height_cm)
    if top < 0:
        raise FitError(f"{height_cm} cm does not fit the canvas (max ~{(FEET_Y - PX_OFFSET) / PX_PER_CM:.0f} cm)")
    return top


def plan(face_w, head_top, feet, height_cm):
    """Scale so the body matches the sheet height; then check the head is the standard size."""
    target = target_body_px(height_cm)
    scale = target / (feet - head_top)
    face = face_w * scale
    ratio = face / FACE_W
    return {
        "scale": scale,
        "target_body_px": target,
        "face_w_px": round(face),
        "head_ratio": round(ratio, 3),
        "body_stretch": round(ratio, 3),
        "ok": abs(ratio - 1) <= HEAD_TOLERANCE,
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


def measure(img):
    """Return face box, head top and feet (full-resolution px) of a transparent RGBA image."""
    A = _alpha(img)
    rows = np.where(A.sum(1) > 2)[0]
    if len(rows) == 0:
        raise FitError("image is empty")
    feet = int(rows[-1])
    s = img.height / DETECT_H
    small = img.resize((max(1, round(img.width / s)), DETECT_H), Image.LANCZOS)
    rgba = np.asarray(small)
    rgb = rgba[..., :3].copy()
    rgb[rgba[..., 3] <= 32] = 255
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    search = gray[: int(feet / s * 0.45)]
    faces = cascade.detectMultiScale(search, 1.05, 5, minSize=(25, 25))
    if len(faces) == 0:
        raise FitError("no front-facing face found; the image must be a standing, front-facing full-body figure")
    x, y, w, h = [int(v * s) for v in max(faces, key=lambda r: r[2] * r[3])]
    cols = np.where(A[:, x:x + w].any(1))[0]
    head_top = int(cols[0])
    return {"face": (x, y, w, h), "head_top": head_top, "chin": y + h, "feet": feet}


def fit(img, height_cm):
    img = ensure_transparent(img)
    m = measure(img)
    x, y, w, h = m["face"]
    p = plan(w, m["head_top"], m["feet"], height_cm)
    s = p["scale"]
    scaled = img.resize((max(1, round(img.width * s)), max(1, round(img.height * s))), Image.LANCZOS)
    face_cx = (x + w / 2) * s
    dx = round(CANVAS_W / 2 - face_cx)
    dy = round(FEET_Y - m["feet"] * s)
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    canvas.alpha_composite(scaled, (max(dx, 0), max(dy, 0)), (max(-dx, 0), max(-dy, 0)))
    head_top_out = round(m["head_top"] * s + dy)
    warnings = []
    if head_top_out < 0:
        raise FitError("head would be cut off at the top of the canvas")
    A = _alpha(canvas)
    if A[0].any():
        warnings.append("something (prop/weapon) touches the top edge and is cropped")
    if A[:, 0].any() or A[:, -1].any():
        warnings.append("figure or prop touches the left/right edge and is cropped")
    report = dict(p, height_cm=height_cm, head_top_y=head_top_out,
                  target_head_top_y=target_head_top(height_cm), feet_y=FEET_Y, warnings=warnings)
    if not p["ok"]:
        if p["head_ratio"] > 1:
            report["fix"] = (f"Head is {p['head_ratio']:.2f}x the standard size for this height: keep the head, "
                             f"make the body (neck to feet) longer by about x{p['body_stretch']:.2f}, then run again.")
        else:
            report["fix"] = (f"Head is {p['head_ratio']:.2f}x the standard size for this height: keep the head, "
                             f"make the body (neck to feet) shorter by about x{p['body_stretch']:.2f}, then run again.")
    return {"image": canvas, "report": report}


def preview(img, height_cm):
    bg = Image.new("RGBA", img.size, BG_PREVIEW)
    bg.alpha_composite(img)
    d = ImageDraw.Draw(bg)
    top = target_head_top(height_cm)
    for yy, c in [(top, "yellow"), (top + HEAD_PX, "red"), (FEET_Y, "cyan")]:
        d.line([(0, yy), (CANVAS_W, yy)], fill=c, width=12)
    return bg.convert("RGB").resize((CANVAS_W // 4, CANVAS_H // 4), Image.LANCZOS)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--name", required=True, help="character name = output file name (sheet memberMain.name)")
    ap.add_argument("--height", type=float, required=True, help="heightCm from sheet memberMain")
    ap.add_argument("--out", default=str(pathlib.Path.home() / "Pictures/images/characters"))
    ap.add_argument("--force", action="store_true", help="overwrite an existing <name>.png (old one is backed up)")
    ap.add_argument("--allow-off-spec", action="store_true", help="write even if body proportions are off spec")
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    try:
        res = fit(Image.open(a.input), a.height)
    except (FitError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 3
    rep = res["report"]
    (out / "_fit-preview").mkdir(parents=True, exist_ok=True)
    prev = out / "_fit-preview" / f"{a.name}.jpg"
    preview(res["image"], a.height).save(prev, quality=85)
    rep["preview"] = str(prev)
    target = out / f"{a.name}.png"
    if not rep["ok"] and not a.allow_off_spec:
        rep["written"] = None
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 2
    if target.exists():
        if not a.force:
            rep.update(ok=False, written=None, error=f"{target.name} exists; rerun with --force to replace it")
            print(json.dumps(rep, ensure_ascii=False, indent=1))
            return 3
        bak = out / "_fit-backup"
        bak.mkdir(exist_ok=True)
        shutil.copy2(target, bak / f"{a.name}.{time.strftime('%Y%m%d-%H%M%S')}.png")
    res["image"].save(target, optimize=True)
    rep["written"] = str(target)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
