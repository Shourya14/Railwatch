from io import BytesIO
from PIL import Image
from fastapi.testclient import TestClient
from backend import track as trackmod
from backend.main import create_app

def client(tmp_path):
    c = TestClient(create_app(tmp_path, "device", "review", lambda: 1795249800))
    c.headers["X-API-Key"] = "device"
    return c

def photo():
    out = BytesIO()
    Image.new("RGB", (32, 32)).save(out, "JPEG")
    return {"image": ("p.jpg", out.getvalue())}

def send(c, event, lat, lon, km="12.4", segment="North Line", acc="5", sensor="IR_GAP"):
    return c.post("/reports", data=dict(segment=segment, km=km, sensor=sensor, lat=str(lat), lon=str(lon),
                  accuracy=acc, device_id="car", client_event_id=event), files=photo())

def test_snap_derives_km_and_segment():
    track = trackmod.load(trackmod.Path(__file__).with_name("track.json"))
    segment, km, dist = trackmod.snap(track, 18.5204, 73.8567)
    assert segment == "North Line" and abs(km - 12.4) < 0.05 and dist < 5
    assert trackmod.snap(track, 19.5, 75.0) is None

def test_gps_overrides_typed_km_and_is_idempotent(tmp_path):
    c = client(tmp_path)
    first = send(c, "e1", 18.5204, 73.8567, km="99", segment="East Spur").json()
    assert first["segment"] == "North Line" and abs(first["km"] - 12.4) < 0.05
    assert send(c, "e1", 18.5204, 73.8567, km="99", segment="East Spur").json() == first
    assert first["audit"][0]["detail"]["location"]["typed"] == {"segment": "East Spur", "km": 99.0}

def test_far_apart_fixes_do_not_merge_even_with_same_typed_km(tmp_path):
    c = client(tmp_path)
    a = send(c, "a", 18.5204, 73.8567, sensor="UV_OBJECT").json()
    b = send(c, "b", 18.5204 + 0.0027, 73.8567, sensor="UV_OBJECT").json()   # ~300 m north
    assert a["id"] != b["id"]
    assert len(c.get("/reports").json()) == 2

def test_nearby_noncritical_fixes_merge(tmp_path):
    c = client(tmp_path)
    a = send(c, "a", 18.5204, 73.8567, sensor="UV_OBJECT").json()
    b = send(c, "b", 18.5204 + 0.00009, 73.8567, sensor="UV_OBJECT").json()  # ~10 m
    assert a["id"] == b["id"] and len(b["sightings"]) == 2


def test_gap_and_obstacle_at_identical_coordinates_have_separate_reports(tmp_path):
    c = client(tmp_path)
    gap = send(c, "gap", 18.5204, 73.8567).json()
    obstacle = send(c, "obstacle", 18.5204, 73.8567, sensor="IR_OBSTRUCTION").json()
    assert gap["id"] != obstacle["id"]
    assert obstacle["sensor"] == "IR_OBSTRUCTION"
    assert len(c.get("/reports").json()) == 2
