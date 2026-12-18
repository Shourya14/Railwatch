import numpy as np
from io import BytesIO
from PIL import Image
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.test_vision import scene

def jpeg(kind):
    out = BytesIO()
    scene(kind).save(out, "JPEG")
    return out.getvalue()

def client(tmp_path, monkeypatch):
    monkeypatch.delenv("RAILWATCH_MODEL", raising=False)
    c = TestClient(create_app(tmp_path, "device", "review", lambda: 1795249800))
    c.headers["X-API-Key"] = "device"
    return c

def send(c, event, sensor, kind=None, km="1"):
    files = {"image": ("p.jpg", jpeg(kind), "image/jpeg")} if kind else None
    return c.post("/reports", data=dict(segment="North Line", km=km, sensor=sensor, device_id="car",
                                        client_event_id=event), files=files).json()

def test_confirmed_only_when_sensor_and_photo_agree(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    assert send(c, "a", "IR_GAP", "gap")["verification"]["state"] == "CONFIRMED"

def test_sensor_with_disagreeing_or_blank_photo_stays_active_but_unconfirmed(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    wrong = send(c, "b", "IR_OBSTRUCTION", "gap")          # photo shows a gap, sensor said obstruction
    assert wrong["verification"]["state"] == "SENSOR_ONLY" and wrong["status"] in ("SCHEDULED", "ESCALATED")
    blank = send(c, "c", "IR_GAP", "blank", km="5")
    assert blank["verification"]["state"] == "SENSOR_ONLY" and blank["priority"] == "Critical"
    assert any(a["action"] == "verification" for a in blank["audit"])

def test_sensor_without_photo_is_unconfirmed_not_dropped(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    report = send(c, "d", "IR_GAP", km="9")
    assert report["verification"]["state"] == "SENSOR_ONLY" and report["priority"] == "Critical"
    assert c.get("/schedule").json()["blocks"] == ["North Line"]
    assert c.get("/reports").json()[0]["verification"]["state"] == "SENSOR_ONLY"
