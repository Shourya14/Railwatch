"""Snap GPS fixes to a km-marker track and measure distances between fixes."""
import json
import math
from pathlib import Path

EARTH = 6371008.8

def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2-p1)/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(math.radians(lon2-lon1)/2)**2
    return 2*EARTH*math.asin(math.sqrt(a))

def load(path):
    """Return the track dict, or None when the file is absent or unusable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        segments = {name: [tuple(map(float, p)) for p in pts] for name, pts in data["segments"].items()
                    if len(pts) >= 2}
        return dict(radius=float(data.get("snap_radius_m", 150)), segments=segments) if segments else None
    except (OSError, ValueError, KeyError, TypeError):
        return None

def snap(track, lat, lon):
    """Nearest point on any segment: (segment, km, distance_m), or None if outside the snap radius."""
    if not track:
        return None
    best = None
    for name, pts in track["segments"].items():
        for (la1, lo1, k1), (la2, lo2, k2) in zip(pts, pts[1:]):
            # Local flat projection in metres, origin at the first marker.
            cos = math.cos(math.radians(la1))
            def xy(a, b): return (math.radians(b-lo1)*EARTH*cos, math.radians(a-la1)*EARTH)
            px, py = xy(lat, lon)
            bx, by = xy(la2, lo2)
            length2 = bx*bx + by*by
            t = 0 if length2 == 0 else max(0, min(1, (px*bx + py*by)/length2))
            dist = math.hypot(px - t*bx, py - t*by)
            if best is None or dist < best[2]:
                best = (name, k1 + t*(k2-k1), dist)
    return best if best and best[2] <= track["radius"] else None
