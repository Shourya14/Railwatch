import numpy as np
from PIL import Image
from fastapi.testclient import TestClient
from io import BytesIO
from ml import vision
from backend.main import create_app

def scene(kind, seed=1):
    r = np.random.default_rng(seed)
    g = r.normal(125, 12, (480, 640)).clip(0, 255)
    g[:, 270:282] = 190
    g[:, 360:372] = 190
    if kind == "gap":
        g[330:352, 200:440] = 35
    if kind == "obstruction":
        g[300:370, 305:345] = 40
    return Image.fromarray(g.astype("uint8")).convert("RGB")

def test_synthetic_gap_and_obstruction_are_found():
    for seed in (1, 2, 3):
        assert vision.inspect(scene("gap", seed))[0]["label"] == "rail_gap"
        assert vision.inspect(scene("obstruction", seed))[0]["label"] == "obstruction"

def test_blank_rail_is_unconfirmed_never_no_defect():
    for seed in (1, 2, 3):
        verdict = vision.analyze_cv(scene("blank", seed), "IR_GAP")
        assert verdict["is_defect"] is None and verdict["label"] != "no_defect" and "Unconfirmed" in verdict["description"]

def test_analyze_endpoint_returns_annotated_image(tmp_path, monkeypatch):
    monkeypatch.delenv("RAILWATCH_MODEL", raising=False)
    c = TestClient(create_app(tmp_path, "device", "review"))
    out = BytesIO()
    scene("gap").save(out, "JPEG")
    reply = c.post("/analyze?sensor=IR_GAP&annotate=1", content=out.getvalue(), headers={"X-API-Key": "device"})
    body = reply.json()
    assert reply.status_code == 200 and body["source"] == "opencv_heuristic" and body["opencv"]["label"] == "rail_gap"
    assert len(body["annotated"]) > 1000 and set(body["details"]) >= {"gap_score", "obstruction_score", "roi"}
