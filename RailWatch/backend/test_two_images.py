from io import BytesIO
from PIL import Image
from fastapi.testclient import TestClient
from backend.main import create_app

def jpeg(colour):
    out = BytesIO()
    Image.new("RGB", (32, 32), colour).save(out, "JPEG")
    return out.getvalue()

def test_pre_and_post_event_photos_share_one_sighting_and_retry_is_safe(tmp_path):
    c = TestClient(create_app(tmp_path, "device", "review", lambda: 1795249800))
    c.headers["X-API-Key"] = "device"
    data = dict(segment="North Line", km="12.4", sensor="IR_GAP", device_id="car", client_event_id="e1")
    files = [("image", ("e1-pre.jpg", jpeg("red"), "image/jpeg")), ("image", ("e1.jpg", jpeg("blue"), "image/jpeg"))]
    first = c.post("/reports", data=data, files=files)
    assert first.status_code == 200 and len(first.json()["images"]) == 2
    retry = c.post("/reports", data=data, files=files)      # phone retry after a lost response
    assert retry.status_code == 200 and retry.json() == first.json()
    assert len(list((tmp_path / "images").glob("*.jpg"))) == 2

def test_health_reports_missing_model(tmp_path, monkeypatch):
    monkeypatch.delenv("RAILWATCH_MODEL", raising=False)
    c = TestClient(create_app(tmp_path, "device", "review"))
    assert c.get("/health").json()["ml"].startswith("no model")
