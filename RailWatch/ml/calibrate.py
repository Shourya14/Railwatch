"""Tune the OpenCV check on your own labelled photos.

    python -m ml.calibrate PHOTOS_DIR [--roi x0,y0,x1,y1] [--annotate OUT_DIR] [--write]

PHOTOS_DIR holds one folder per class: rail_gap/, obstruction/, no_defect/ (any missing folder is skipped).
Prints each class's score range and how the current thresholds perform, suggests thresholds, and with
--write saves them to ml/vision_config.json (used automatically by the backend). --annotate saves pictures
showing what the check looked at, so you can move the region of interest onto the rail.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from ml import vision

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("photos", type=Path)
    parser.add_argument("--roi", help="region of the frame to inspect as x0,y0,x1,y1 fractions, e.g. 0.2,0.3,0.8,1.0")
    parser.add_argument("--annotate", type=Path, help="folder to save annotated pictures into")
    parser.add_argument("--write", action="store_true", help="save suggested thresholds to ml/vision_config.json")
    args = parser.parse_args()
    cfg = vision.config()
    if args.roi:
        cfg["roi"] = [float(v) for v in args.roi.split(",")]
        if len(cfg["roi"]) != 4 or not all(0 <= v <= 1 for v in cfg["roi"]):
            parser.error("--roi needs four fractions between 0 and 1")
    scores = {}
    for cls in ("rail_gap", "obstruction", "no_defect"):
        folder = args.photos / cls
        files = sorted(p for p in folder.glob("*") if p.suffix.lower() in EXTENSIONS) if folder.is_dir() else []
        rows = []
        for path in files:
            with Image.open(path) as image:
                verdict, details, jpeg = vision.annotate(image, cfg)
            rows.append((details["gap_score"], details["obstruction_score"], verdict["label"]))
            if args.annotate:
                args.annotate.mkdir(parents=True, exist_ok=True)
                (args.annotate / f"{cls}-{path.stem}.jpg").write_bytes(jpeg)
        scores[cls] = rows
        print(f"\n{cls}: {len(rows)} photos")
        if rows:
            g, o = np.array([r[0] for r in rows]), np.array([r[1] for r in rows])
            print(f"  gap score         min {g.min():.2f}  median {np.median(g):.2f}  max {g.max():.2f}")
            print(f"  obstruction score min {o.min():.2f}  median {np.median(o):.2f}  max {o.max():.2f}")
            if cls != "no_defect":
                hit = sum(1 for r in rows if r[2] == cls)
                print(f"  flagged as {cls} at current thresholds: {hit}/{len(rows)}")
            else:
                false = sum(1 for r in rows if r[2] is not None)
                print(f"  wrongly flagged as a defect at current thresholds: {false}/{len(rows)}")
    suggestion = {}
    for cls, index, key in (("rail_gap", 0, "gap_threshold"), ("obstruction", 1, "obstruction_threshold")):
        positive = [r[index] for r in scores[cls]]
        negative = [r[index] for cls_name, rows in scores.items() if cls_name != cls for r in rows]
        if len(positive) >= 5 and len(negative) >= 5:
            low, high = float(np.percentile(positive, 20)), float(np.percentile(negative, 95))
            suggestion[key] = round((low + high) / 2, 2)
            note = "" if low > high else "  WARNING: the classes overlap, so this check cannot separate them on your photos. Use a trained model."
            print(f"\nSuggested {key}: {suggestion[key]} (20th percentile of {cls} {low:.2f}, 95th of others {high:.2f}){note}")
        else:
            print(f"\nNot enough photos to suggest {key} (need at least 5 of {cls} and 5 of the others).")
    if args.write and (suggestion or args.roi):
        out = Path(__file__).with_name("vision_config.json")
        out.write_text(json.dumps({**({"roi": cfg["roi"]} if args.roi else {}), **suggestion}, indent=1))
        print(f"\nSaved {out}")
    print("\nThese are heuristics. Even good numbers here do not make them a safety check: the sensor event still decides.")

if __name__ == "__main__":
    main()
