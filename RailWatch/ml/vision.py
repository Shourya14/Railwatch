"""Classical OpenCV checks, used when no trained model is loaded.

These are simple, explainable heuristics (a dark band across the rail for a gap, a compact high-contrast
blob for an obstruction). They are NOT validated: tune them on your own labelled photos with
`python -m ml.calibrate`. They can confirm a possible defect or return "Unconfirmed, inspect"; they
never say "no defect", so a sensor hazard is never silenced by this module.
"""
import json
import os
from pathlib import Path

import cv2
import numpy as np

DEFAULTS = dict(
    roi=[0.2, 0.3, 0.8, 1.0],     # x0, y0, x1, y1 as fractions of the frame: where the rail is in YOUR mount
    width=640,                    # frames are scaled to this width before analysis
    gap_threshold=0.5,            # gap score needed to report a possible gap
    gap_depth=40,                 # grey levels darker than the rail surface that counts as full strength
    gap_min_rows=0.02,            # band height limits, as a fraction of the region of interest
    gap_max_rows=0.20,
    obstruction_threshold=0.5,
    obstruction_contrast=35,      # grey-level difference from the local background
    obstruction_min_area=0.02,    # blob area limits, as a fraction of the region of interest
    obstruction_max_area=0.5,
    obstruction_max_aspect=3.5,   # rails are long and thin; reject elongated shapes
    obstruction_min_extent=0.5,   # blob area / bounding box area; rejects plus or L shapes made by rails joining other marks
)

def config():
    cfg = dict(DEFAULTS)
    path = Path(os.getenv("RAILWATCH_VISION_CONFIG") or Path(__file__).with_name("vision_config.json"))
    try:
        cfg.update({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return cfg

def _prepare(image, cfg):
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    if width > cfg["width"]:
        rgb = cv2.resize(rgb, (cfg["width"], max(1, int(height * cfg["width"] / width))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    x0, y0, x1, y1 = cfg["roi"]
    box = (int(x0 * w), int(y0 * h), max(int(x0 * w) + 8, int(x1 * w)), max(int(y0 * h) + 8, int(y1 * h)))
    roi = cv2.GaussianBlur(gray[box[1]:box[3], box[0]:box[2]], (5, 5), 0)
    return rgb, roi, box

def _gap(roi, cfg):
    """A dark band running across the region: returns (score, (first_row, last_row) or None)."""
    h, _ = roi.shape
    rows = roi.mean(axis=1).astype(np.float32)
    depth = np.median(rows) - rows
    dark = depth > cfg["gap_depth"] * 0.5
    best = (0, 0, 0)
    i = 0
    while i < h:
        if dark[i]:
            j = i
            while j < h and dark[j]:
                j += 1
            best = max(best, (j - i, i, j))
            i = j
        else:
            i += 1
    run, start, end = best
    if run < cfg["gap_min_rows"] * h or run > cfg["gap_max_rows"] * h:
        return 0.0, None
    columns = roi[start:end].mean(axis=0)
    coverage = float(np.mean(np.median(roi, axis=0) - columns > cfg["gap_depth"] * 0.5))
    strength = min(1.0, float(depth[start:end].mean()) / cfg["gap_depth"])
    return round(coverage * strength, 3), (start, end)

def _obstruction(roi, cfg):
    """A compact blob that differs strongly from its surroundings: returns (score, (x, y, w, h) or None)."""
    scale = 160 / roi.shape[1]
    small = cv2.resize(roi, (160, max(8, int(roi.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    kernel = max(3, (int(0.25 * min(small.shape)) // 2) * 2 + 1)
    diff = cv2.absdiff(small, cv2.medianBlur(small, kernel))
    mask = (diff > cfg["obstruction_contrast"]).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    best_score, best_box = 0.0, None
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        fraction = area / mask.size
        aspect = max(w, h) / max(1, min(w, h))
        if (not cfg["obstruction_min_area"] <= fraction <= cfg["obstruction_max_area"]
                or aspect > cfg["obstruction_max_aspect"] or area / max(1, w * h) < cfg["obstruction_min_extent"]):
            continue
        contrast = float(diff[y:y + h, x:x + w][mask[y:y + h, x:x + w] > 0].mean())
        score = min(1.0, contrast / (cfg["obstruction_contrast"] * 1.5)) * min(1.0, fraction / (cfg["obstruction_min_area"] * 2))
        if score > best_score:
            best_score, best_box = score, (int(x / scale), int(y / scale), int(w / scale), int(h / scale))
    return round(best_score, 3), best_box

def inspect(image, cfg=None):
    """Scores and the verdict for one PIL image. Returns (verdict, details)."""
    cfg = cfg or config()
    rgb, roi, box = _prepare(image, cfg)
    gap, band = _gap(roi, cfg)
    obstruction, blob = _obstruction(roi, cfg)
    details = dict(gap_score=gap, obstruction_score=obstruction, roi=box, gap_rows=band, obstruction_box=blob,
                   frame=rgb.shape[1::-1])
    if gap >= cfg["gap_threshold"] and gap >= obstruction:
        label, score = "rail_gap", gap
    elif obstruction >= cfg["obstruction_threshold"]:
        label, score = "obstruction", obstruction
    else:
        label, score = None, 0.0
    if label is None:
        verdict = dict(label=None, confidence=None, is_defect=None, source="opencv_heuristic",
                       description="Unconfirmed, inspect (OpenCV check found nothing conclusive)")
    else:
        verdict = dict(label=label, confidence=round(min(0.8, 0.5 + 0.3 * score), 2), is_defect=True,
                       source="opencv_heuristic",
                       description=f"Possible {label.replace('_', ' ')} (OpenCV heuristic, unvalidated)")
    return verdict, details

def analyze_cv(image, sensor):
    return inspect(image)[0]

def annotate(image, cfg=None):
    """JPEG bytes showing what the check looked at: region (blue), gap band (red), blob (orange)."""
    cfg = cfg or config()
    verdict, details = inspect(image, cfg)
    rgb, _, box = _prepare(image, cfg)
    canvas = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    x0, y0, x1, y1 = box
    cv2.rectangle(canvas, (x0, y0), (x1, y1), (255, 120, 0), 2)
    if details["gap_rows"]:
        a, b = details["gap_rows"]
        cv2.rectangle(canvas, (x0, y0 + a), (x1, y0 + b), (0, 0, 255), 2)
    if details["obstruction_box"]:
        x, y, w, h = details["obstruction_box"]
        cv2.rectangle(canvas, (x0 + x, y0 + y), (x0 + x + w, y0 + y + h), (0, 165, 255), 2)
    text = f"gap {details['gap_score']:.2f}  obstruction {details['obstruction_score']:.2f}"
    cv2.putText(canvas, text, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3)
    cv2.putText(canvas, text, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    ok, jpeg = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return verdict, details, jpeg.tobytes()
