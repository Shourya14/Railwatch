from io import BytesIO
from PIL import Image
from fastapi.testclient import TestClient
from backend.main import create_app

def test_workflow(tmp_path):
    now = [1795249800]
    client = TestClient(create_app(tmp_path, "device", "review", lambda: now[0]))
    client.headers["X-API-Key"] = "device"
    image = BytesIO()
    Image.new("RGB", (64, 64)).save(image, "JPEG")
    photo = image.getvalue()
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/reports", headers={"X-API-Key": "invalid"}).status_code == 401
    data = dict(segment="North Line", km="12.4", sensor="IR_GAP", lat="20", lon="75",
                accuracy="5", device_id="car", client_event_id="1")
    assert client.post("/reports", data=data, files={"image": ("bad.jpg", b"bad")}).status_code == 422
    assert client.post("/reports", data=data, files={"image": ("huge.jpg", b"x" * (5*1024*1024+1))}).status_code == 413
    def send(event, evidence=photo):
        return client.post("/reports", data=dict(data, client_event_id=event),
                           files={"image": ("photo.jpg", evidence)}).json()
    report = send("1")
    assert send("1") == report
    second = send("2")
    assert second["id"] != report["id"]
    assert second["images"][0]["id"] != report["images"][0]["id"]
    assert len(second["sightings"]) == 1
    assert len(client.get("/reports").json()) == 2
    first = client.get("/reports/" + report["id"]).json()
    assert first["sightings"] == report["sightings"]
    assert first["images"] == report["images"]
    assert client.get("/images/" + report["images"][0]["id"]).headers["content-type"] == "image/jpeg"
    assert client.get("/schedule").json()["blocks"] == ["North Line"]
    assert client.get("/schedule").json()["trains"][0].get("held") is not None
    verdict = client.post("/analyze?sensor=IR_GAP", content=photo).json()
    assert verdict["description"].startswith("Unconfirmed, inspect") and verdict["is_defect"] is None
    url = "/reports/" + report["id"]
    change = dict(action="dismiss", inspector="N Patel", note="Site inspected")
    assert client.patch(url, json=change).status_code == 403
    review = {"X-API-Key": "review"}
    assert client.patch(url, json=dict(change, note=" "), headers=review).status_code == 422
    assert client.patch(url, json=change, headers=review).json()["status"] == "DISMISSED"
    assert client.get("/schedule").json()["blocks"] == ["North Line"]
    assert client.patch("/reports/" + second["id"], json=change, headers=review).status_code == 200
    assert client.get("/schedule").json()["blocks"] == []
    assert client.patch("/clock", json={"timestamp": now[0]+86400}, headers=review).status_code == 200
    assert client.post("/heartbeat", json={"device_id": "car"}).status_code == 200
    now[0] += 59
    assert client.get("/fleet").json()[0]["online"] == 1
    now[0] += 1
    assert client.get("/fleet").json()[0]["online"] == 0
    client.post("/heartbeat", json={"device_id": "car"})
    assert client.get("/fleet").json()[0]["online"] == 1

def test_camera_sequence_and_sighting_window(tmp_path):
    now = [1795249842]
    client = TestClient(create_app(tmp_path, "device", "review", lambda: now[0]))
    client.headers["X-API-Key"] = "device"
    picture = BytesIO()
    Image.new("RGB", (20, 20)).save(picture, "PNG")
    image = {"image": ("image.png", picture.getvalue())}
    accessory = dict(device_id="car", sequence="42", camera_only="true")
    assert client.post("/reports", data=accessory, files=image).status_code == 404
    metadata = dict(device_id="car", client_event_id="event1", sequence="42",
                    sensor="IR_GAP", segment="North Line", km="15")
    first = client.post("/reports", data=metadata).json()
    assert first["start"] == now[0]+900
    enriched = client.post("/reports", data=accessory, files=image).json()
    assert enriched["id"] == first["id"]
    assert len(enriched["images"]) == 1
    assert client.post("/reports", data=accessory, files=image).json() == enriched
    now[0] += 601
    assert client.post("/reports", data=accessory, files=image).status_code == 404
    later = client.post("/reports", data=dict(metadata, client_event_id="event2")).json()
    assert later["id"] != first["id"]
