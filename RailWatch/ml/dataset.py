"""Prepare grouped train/validation/test splits from reviewed image manifests."""
import argparse
import csv
import hashlib
import random
from collections import defaultdict
from pathlib import Path
import shutil

from PIL import Image
from ml.inference import LABELS

def prepare(manifests, out):
    groups = defaultdict(list)
    by_hash = {}
    for manifest in manifests:
        manifest = Path(manifest)
        with manifest.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                path = (manifest.parent / row["path"]).resolve()
                label, group = row["label"], row["group"].strip()
                if label not in LABELS or not group:
                    raise ValueError(f"Invalid reviewed label or capture group for {path}")
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if digest in by_hash:
                    if by_hash[digest] != (label, group):
                        raise ValueError(f"Duplicate image has conflicting label or group: {path}")
                    continue
                with Image.open(path) as image:
                    image.verify()
                by_hash[digest] = label, group
                groups[group].append((path, label, digest))
    keys = list(sorted(groups))
    if len(keys) < 3:
        raise ValueError("At least three independent groups are required")
    random.Random(42).shuffle(keys)
    counts = defaultdict(int)
    assignments = []
    for index, key in enumerate(keys):
        holdout = max(1, len(keys)//5)
        split = "test" if index < holdout else "val" if index < 2*holdout else "train"
        for path, label, digest in groups[key]:
            counts[split, label] += 1
            assignments.append((path, label, digest, split))
    absent = [f"{split}/{label}" for split in ("train", "val", "test") for label in LABELS
              if not counts[split, label]]
    if absent:
        raise ValueError("More independent labelled groups are needed for " + ", ".join(absent))
    out.mkdir(parents=True, exist_ok=False)
    for path, label, digest, split in assignments:
        folder = out / split / label
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, folder / (digest + path.suffix.lower()))

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifests", nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.manifests, args.out)
