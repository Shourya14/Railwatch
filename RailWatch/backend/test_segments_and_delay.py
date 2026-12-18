from datetime import datetime
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.scheduler import IST

NOW = int(datetime(2026, 11, 21, 10, tzinfo=IST).timestamp())  # 10:00: only Day + On-call crews exist

def client(tmp_path):
    c = TestClient(create_app(tmp_path, "device", "review", lambda: NOW))
    c.headers["X-API-Key"] = "device"
    return c

def post(c, event, segment="North Line", km="1"):
    return c.post("/reports", data=dict(segment=segment, km=km, sensor="IR_GAP", device_id="car", client_event_id=event))

def test_unknown_segment_is_rejected_and_nothing_is_stored(tmp_path):
    c = client(tmp_path)
    r = post(c, "x", segment="Central Line")
    assert r.status_code == 422 and "North Line" in r.json()["detail"]
    assert c.get("/reports").json() == [] and c.get("/schedule").json()["blocks"] == []

def test_third_simultaneous_critical_is_flagged_late(tmp_path):
    c = client(tmp_path)
    for event, segment in (("a", "North Line"), ("b", "East Spur"), ("c", "West Loop")):
        post(c, event, segment)
    jobs = c.get("/reports").json()
    late = [j for j in jobs if j["late_s"] > 0]
    assert len(jobs) == 3 and len(late) == 1 and late[0]["late_s"] >= 3600   # two crews exist at 10:00
    detail = c.get("/reports/" + late[0]["id"]).json()
    assert detail["late_s"] == late[0]["late_s"]
    assert any(a["action"] == "critical delayed" for a in detail["audit"])
