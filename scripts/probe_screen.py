"""Claude's probe: capture the live Clash window and template-match any image(s).

Matching mirrors the bot (``VisionService._resize_template_for_screen`` + TM_CCOEFF_NORMED),
so reported confidences are what the bot would see at the same threshold/region.

Usage (from repo root):
    python scripts/probe_screen.py fullecart.png
    python scripts/probe_screen.py "fullecart*" attack2.png --region top-right
    python scripts/probe_screen.py C:/path/to/crop.png --region 900,0,1000,500 --top 5
    python scripts/probe_screen.py builder.png --image saved_frame.png   # offline frame

Templates: bare names resolve to templates/<aspect>/ (globs allowed); anything else is a path.
Outputs (probe_out/, overwritten each run):
    latest.png            full frame, ROI in cyan, hits green (>= threshold) / red (below)
    latest_frame.png      raw capture, reusable with --image
    zoom_<template>.png   3x crop around each template's best match
"""

from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from app.config import Config  # noqa: E402
from app.services.vision import VisionService  # noqa: E402

OUT_DIR = REPO / "probe_out"

REGIONS = {
    "full": None,
    "top-half": VisionService.top_half_region,
    "bottom-half": VisionService.bottom_half_region,
    "bottom-third": VisionService.bottom_third_region,
    "right-half": VisionService.right_half_region,
    "top-left": VisionService.top_left_quadrant_region,
    "top-right": VisionService.top_right_quadrant_region,
    "bottom-left": VisionService.bottom_left_quadrant_region,
    "bottom-right": VisionService.bottom_right_quadrant_region,
}


def resolve_templates(specs: list[str], aspect: str) -> list[Path]:
    tpl_dir = REPO / "templates" / aspect
    out: list[Path] = []
    for spec in specs:
        p = Path(spec)
        if p.is_file():
            out.append(p.resolve())
            continue
        name = spec if Path(spec).suffix else spec + ".png"
        hits = sorted(Path(h) for h in glob.glob(str(tpl_dir / name)))
        if not hits:
            hits = sorted(Path(h) for h in glob.glob(spec))
        if not hits:
            print(f"!! no template matches '{spec}' (looked in {tpl_dir})")
        out.extend(hits)
    return out


def parse_region(spec: str, frame: np.ndarray):
    if spec in REGIONS:
        fn = REGIONS[spec]
        return fn(frame) if fn else None
    x, y, w, h = (int(v) for v in spec.split(","))
    return (x, y, w, h)


def top_matches(result: np.ndarray, tw: int, th: int, n: int):
    """Up to n non-overlapping peaks (score, x, y) in a matchTemplate result."""
    res = result.copy()
    peaks = []
    for _ in range(n):
        _, val, _, loc = cv2.minMaxLoc(res)
        if val <= -1:
            break
        peaks.append((float(val), loc[0], loc[1]))
        x0, y0 = max(0, loc[0] - tw // 2), max(0, loc[1] - th // 2)
        res[y0 : loc[1] + th // 2 + 1, x0 : loc[0] + tw // 2 + 1] = -1
    return peaks


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("templates", nargs="+", help="template names/globs or image paths")
    ap.add_argument("--region", default="full", help=f"{'|'.join(REGIONS)} or x,y,w,h (default full)")
    ap.add_argument("--threshold", type=float, default=0.8, help="FOUND cutoff (default 0.8, bot default)")
    ap.add_argument("--top", type=int, default=1, help="list N best non-overlapping peaks per template")
    ap.add_argument("--no-scale", action="store_true", help="don't rescale template to the capture size")
    ap.add_argument("--image", help="match against a saved frame instead of the live window")
    args = ap.parse_args()

    cfg = Config()
    if args.image:
        frame = cv2.imread(args.image)
        if frame is None:
            print(f"Could not read image {args.image}")
            return 1
    else:
        from app.services.window import WindowService

        ws = WindowService()
        if not ws.find_window():
            print("Clash window not found")
            return 1
        frame = ws.screenshot()
        if frame is None:
            print("Screenshot failed")
            return 1
    cfg.set_target_size_from_frame(frame)

    h, w = frame.shape[:2]
    roi = parse_region(args.region, frame)
    rx, ry, rw, rh = roi if roi else (0, 0, w, h)
    search = frame[ry : ry + rh, rx : rx + rw]

    print(f"screen={w}x{h} aspect={cfg.aspect_key} ref={cfg.ref_width}x{cfg.ref_height}")
    print(f"region={args.region} -> (x={rx}, y={ry}, w={rw}, h={rh})  threshold={args.threshold}")
    print()

    OUT_DIR.mkdir(exist_ok=True)
    for old in OUT_DIR.glob("zoom_*.png"):
        old.unlink()
    vis = frame.copy()
    cv2.rectangle(vis, (rx, ry), (rx + rw - 1, ry + rh - 1), (255, 255, 0), 2)

    templates = resolve_templates(args.templates, cfg.aspect_key)
    for tpl_path in templates:
        tpl = cv2.imread(str(tpl_path))
        label = tpl_path.name
        if tpl is None:
            print(f"!! unreadable: {tpl_path}")
            continue
        raw_h, raw_w = tpl.shape[:2]
        if not args.no_scale:
            tpl = VisionService._resize_template_for_screen(tpl, frame)
        th, tw = tpl.shape[:2]
        if tw > rw or th > rh:
            print(f"{label}: template {tw}x{th} larger than region — skipped")
            continue

        result = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
        peaks = top_matches(result, tw, th, max(1, args.top))
        best = peaks[0][0]
        status = "FOUND" if best >= args.threshold else "NOT FOUND"
        print(f"{label}  [{raw_w}x{raw_h} -> {tw}x{th}]  {status}  best={best:.4f}")

        for i, (score, lx, ly) in enumerate(peaks):
            cx, cy = rx + lx + tw // 2, ry + ly + th // 2
            print(f"    #{i + 1} conf={score:.4f} center=({cx},{cy}) box=({rx + lx},{ry + ly},{tw},{th})")
            color = (0, 255, 0) if score >= args.threshold else (0, 0, 255)
            cv2.rectangle(vis, (rx + lx, ry + ly), (rx + lx + tw, ry + ly + th), color, 2)
            tag = f"{tpl_path.stem} {score:.3f}" + (f" #{i + 1}" if args.top > 1 else "")
            cv2.putText(vis, tag, (rx + lx + tw + 4, ry + ly + th // 2),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        # zoom crop around best match: template-sized padding on each side, 3x
        _, lx, ly = peaks[0]
        x0, y0 = max(0, rx + lx - tw), max(0, ry + ly - th)
        x1, y1 = min(w, rx + lx + 2 * tw), min(h, ry + ly + 2 * th)
        crop = frame[y0:y1, x0:x1].copy()
        cv2.rectangle(crop, (rx + lx - x0, ry + ly - y0), (rx + lx - x0 + tw, ry + ly - y0 + th), (0, 255, 0), 1)
        crop = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
        cv2.imwrite(str(OUT_DIR / f"zoom_{tpl_path.stem}.png"), crop)

    cv2.imwrite(str(OUT_DIR / "latest.png"), vis)
    cv2.imwrite(str(OUT_DIR / "latest_frame.png"), frame)
    print()
    print(f"Saved: {OUT_DIR / 'latest.png'}  (+ latest_frame.png, zoom_*.png)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
