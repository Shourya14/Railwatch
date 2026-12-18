import asyncio
import hashlib
import io
import json
import math
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager, closing, contextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile

from backend.scheduler import ACTIVE, PRIORITY, TRAINS, plan
from backend import track as trackmod
from ml.inference import analyze

SENSORS = {"IR_GAP": "Critical", "IR_OBSTRUCTION": "Critical", "UV_OBJECT": "High",
           "CAMERA": "Medium"}
LIMIT = 5 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS reports(
 id TEXT PRIMARY KEY, segment TEXT, km REAL, priority TEXT, sensor TEXT,
 created INTEGER, updated INTEGER, status TEXT, start INTEGER, end INTEGER, crew TEXT);
CREATE TABLE IF NOT EXISTS sightings(
 device TEXT, event TEXT, report TEXT REFERENCES reports(id), segment TEXT,
 km REAL, sensor TEXT, lat REAL, lon REAL, accuracy REAL, seen INTEGER,
 sequence INTEGER, received INTEGER,
 PRIMARY KEY(device,event));
CREATE TABLE IF NOT EXISTS images(
 id TEXT PRIMARY KEY, device TEXT, event TEXT, report TEXT REFERENCES reports(id),
 digest TEXT, verdict TEXT, UNIQUE(device,event,digest));
CREATE TABLE IF NOT EXISTS audit_log(
 id INTEGER PRIMARY KEY, report TEXT, timestamp INTEGER, actor TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS devices(
 id TEXT PRIMARY KEY, received INTEGER, online INTEGER, queue_age INTEGER,
 queue_count INTEGER, controller INTEGER, camera INTEGER);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""
class Disposition(BaseModel):
    action: str
    inspector: str = Field(min_length=1, max_length=100)
    note: str = Field(min_length=1, max_length=2000)

class Heartbeat(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    queue_age: int = Field(default=0, ge=0)
    queue_count: int = Field(default=0, ge=0)
    controller: bool = True
    camera: bool | None = None

class Clock(BaseModel):
    timestamp: int | None = Field(default=None, ge=1_577_836_800, le=4_102_444_800)

LATE_AFTER = 60  # seconds beyond the 15-minute critical start target before a delay is flagged

def late_seconds(row):
    """How far a scheduled critical starts beyond its 15-minute target (0 if on time or not applicable)."""
    if row.get("priority") != "Critical" or row.get("status") != "SCHEDULED" or row.get("start") is None:
        return 0
    late = row["start"] - (row["created"] + 900)
    return late if late > LATE_AFTER else 0

EXPECTED = {"IR_GAP": "rail_gap", "IR_OBSTRUCTION": "obstruction", "UV_OBJECT": "obstruction"}

def verification(conn, report_id):
    """CONFIRMED only when a sensor reading AND a photo verdict agree on the defect type.

    Anything else is SENSOR_ONLY. The report stays active and scheduled either way: a photo can never
    dismiss a sensor hazard, only a named inspector can.
    """
    sensors = sorted({r["sensor"] for r in conn.execute("SELECT sensor FROM sightings WHERE report=?", (report_id,))})
    verdicts = [json.loads(r["verdict"]) for r in conn.execute("SELECT verdict FROM images WHERE report=?", (report_id,))]
    if not verdicts:
        return dict(state="SENSOR_ONLY", sensors=sensors, reason="No photo has been analysed yet")
    for verdict in verdicts:
        for sensor in sensors:
            if verdict.get("is_defect") is True and verdict.get("label") == EXPECTED.get(sensor):
                return dict(state="CONFIRMED", sensors=sensors, sensor=sensor, label=verdict["label"],
                            confidence=verdict.get("confidence"), source=verdict.get("source"))
    return dict(state="SENSOR_ONLY", sensors=sensors,
                reason=f"Sensor fired ({', '.join(sensors)}) but no photo shows a matching defect")

MERGE_M = 25  # base merge distance; each fix adds its accuracy radius, capped at 25 m

def same_spot(km, lat, lon, accuracy, other):
    if lat is not None and other["lat"] is not None:
        reach = MERGE_M + min(accuracy or 0, 25) + min(other["accuracy"] or 0, 25)
        return trackmod.haversine(lat, lon, other["lat"], other["lon"]) <= reach
    return abs(km - other["km"]) < 0.000001

def create_app(directory=None, key=None, inspector_key=None, wall=time.time, track_file=None):
    root = Path(directory or os.getenv("RAILWATCH_DATA", "data")).resolve()
    (root / "images").mkdir(parents=True, exist_ok=True)
    track = trackmod.load(track_file or os.getenv("RAILWATCH_TRACK") or Path(__file__).with_name("track.json"))
    api_key = key or os.getenv("RAILWATCH_API_KEY")
    review_key = inspector_key or os.getenv("RAILWATCH_INSPECTOR_KEY")
    if api_key and api_key == review_key:
        raise RuntimeError("Use distinct device and inspector API keys")
    def expire_devices():
        with db() as conn:
            expire(conn, int(wall()))

    async def monitor():
        from starlette.concurrency import run_in_threadpool
        while True:
            await run_in_threadpool(expire_devices)
            await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(monitor())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="RailWatch Simulation", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=os.getenv(
        "RAILWATCH_ORIGINS", "http://localhost:5173").split(","),
        allow_methods=["GET", "POST", "PATCH"], allow_headers=["X-API-Key", "Content-Type"])

    @contextmanager
    def db():
        with closing(sqlite3.connect(root / "railwatch.sqlite3", timeout=15)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    with db() as conn:
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(sightings)")}
        if "sequence" not in columns:
            conn.execute("ALTER TABLE sightings ADD COLUMN sequence INTEGER")
        if "received" not in columns:
            conn.execute("ALTER TABLE sightings ADD COLUMN received INTEGER")
            conn.execute("UPDATE sightings SET received=seen")
        conn.execute("CREATE INDEX IF NOT EXISTS sightings_sequence ON sightings(device, sequence, received)")
        conn.execute("CREATE INDEX IF NOT EXISTS sightings_report ON sightings(report, received)")

    def matches(provided, expected):
        return bool(expected) and secrets.compare_digest(provided.encode(), expected.encode())

    def auth(request: Request):
        provided = request.headers.get("X-API-Key", "")
        if not (matches(provided, api_key) or matches(provided, review_key)):
            raise HTTPException(401, "Valid API key required")

    def inspector(request: Request):
        if not matches(request.headers.get("X-API-Key", ""), review_key):
            raise HTTPException(403, "Inspector key required")

    def audit(conn, action, detail, report=None, actor="system"):
        conn.execute("INSERT INTO audit_log(report,timestamp,actor,action,detail) VALUES(?,?,?,?,?)",
                     (report, int(wall()), actor, action, json.dumps(detail)))

    def simulation_time(conn):
        row = conn.execute("SELECT value FROM settings WHERE key='clock'").fetchone()
        return int(row["value"]) if row else int(wall())

    def replan(conn):
        now = simulation_time(conn)
        rows = [dict(r) for r in conn.execute("SELECT * FROM reports")]
        decisions, trains, blocks = plan(rows, now)
        for row in rows:
            if row["id"] not in decisions:
                continue
            slot = decisions[row["id"]]
            after = ("SCHEDULED", slot["start"], slot["end"], slot["crew"]) if slot else (
                "ESCALATED", None, None, None)
            before = tuple(row[k] for k in ("status", "start", "end", "crew"))
            if after != before:
                conn.execute("UPDATE reports SET status=?,start=?,end=?,crew=? WHERE id=?",
                             (*after, row["id"]))
                audit(conn, "schedule", {"before": before, "after": after}, row["id"])
                delay = late_seconds(dict(row, status=after[0], start=after[1]))
                if delay:
                    audit(conn, "critical delayed", {"seconds_after_target": delay, "crew": after[3]}, row["id"])
        return dict(now=now, trains=trains, blocks=blocks, jobs=[
            dict(r, late_s=late_seconds(dict(r))) for r in conn.execute(
                "SELECT * FROM reports WHERE status IN ('SCHEDULED','ESCALATED')")])

    def detail(conn, report_id):
        row = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Report not found")
        data = dict(row)
        data["late_s"] = late_seconds(data)
        data["verification"] = verification(conn, report_id)
        data["sightings"] = [dict(r) for r in conn.execute(
            "SELECT * FROM sightings WHERE report=? ORDER BY seen DESC", (report_id,))]
        data["images"] = [dict(id=r["id"], **json.loads(r["verdict"])) for r in conn.execute(
            "SELECT id,verdict FROM images WHERE report=?", (report_id,))]
        data["verdict"] = max(data["images"], key=lambda r: (
            2 if r["is_defect"] is True else 1 if r["is_defect"] is None else 0,
            {"rail_gap": 3, "obstruction": 2, "surface_defect": 1}.get(r["label"], 0),
            r["confidence"] or 0), default=None)
        data["audit"] = [dict(r, detail=json.loads(r["detail"])) for r in conn.execute(
            "SELECT * FROM audit_log WHERE report=? ORDER BY id", (report_id,))]
        return data

    @app.get("/health")
    def health():
        with db() as conn:
            conn.execute("SELECT 1")
        model = os.getenv("RAILWATCH_MODEL")
        return {"status": "ok", "mode": "simulation",
                "ml": "model configured" if model and Path(model).is_file() else "no model: OpenCV heuristic only, never reports no defect"}

    @app.post("/reports", dependencies=[Depends(auth)])
    async def post_report(request: Request):
        # Stream into a bounded buffer before passing the body to the multipart parser.
        chunks = bytearray()
        async for chunk in request.stream():
            if len(chunks) + len(chunk) > 2*LIMIT + 65536:
                raise HTTPException(413, "Report upload too large")
            chunks.extend(chunk)
        async def receive():
            return {"type": "http.request", "body": bytes(chunks), "more_body": False}
        bounded = Request(request.scope, receive)
        async with bounded.form(max_files=2, max_fields=12, max_part_size=4096) as form:
            def value(name):
                raw = form.get(name, "")
                return raw.strip() if isinstance(raw, str) else ""
            from starlette.concurrency import run_in_threadpool
            if value("camera_only") == "true":
                device = value("device_id")
                sequence = value("sequence")
                if not device or len(device) > 100 or not sequence.isascii() or not sequence.isdigit() or len(sequence) > 10 or int(sequence) > 4294967295:
                    raise HTTPException(422, "Device and valid sequence required")
                with db() as conn:
                    hits = conn.execute("SELECT * FROM sightings WHERE device=? AND sequence=? AND received>=?",
                                        (device, int(sequence), int(wall())-600)).fetchall()
                if not hits:
                    raise HTTPException(404, "Phone sighting has not arrived")
                if len(hits) != 1:
                    raise HTTPException(409, "Sequence is ambiguous after controller restart")
                hit = hits[0]
                evidence = await images_from(form)
                if not evidence:
                    raise HTTPException(422, "Image required for camera evidence")
                return await run_in_threadpool(ingest, device, hit["event"], hit["segment"], hit["sensor"],
                                               hit["km"], hit["lat"], hit["lon"], hit["accuracy"], evidence,
                                               int(sequence))
            device, event, segment, sensor = map(value, ("device_id", "client_event_id", "segment", "sensor"))
            if any(not x or len(x) > 100 for x in (device, event, segment)) or sensor not in SENSORS:
                raise HTTPException(422, "Invalid device, event, segment or sensor")
            def number(name, low, high, required=False):
                raw = value(name)
                if not raw and not required:
                    return None
                try:
                    result = float(raw)
                    if math.isfinite(result) and low <= result <= high:
                        return result
                except ValueError:
                    pass
                raise HTTPException(422, f"Invalid {name}")
            km = number("km", 0, 100000, True)
            lat, lon, accuracy = (number("lat", -90, 90), number("lon", -180, 180), number("accuracy", 0, 100000))
            if (lat is None) != (lon is None) or (accuracy is not None and lat is None):
                raise HTTPException(422, "Supply GPS latitude and longitude together")
            sequence = number("sequence", 0, 4294967295)
            if sequence is not None and sequence != int(sequence):
                raise HTTPException(422, "Invalid sequence")
            located = None
            if lat is not None:
                found = trackmod.snap(track, lat, lon)
                if found:
                    located = dict(typed=dict(segment=segment, km=km), snapped_m=round(found[2], 1))
                    segment, km = found[0], round(found[1], 3)
            if segment not in TRAINS:
                raise HTTPException(422, f"Unknown segment '{segment}'. Known segments: {', '.join(TRAINS)}")
            evidence = await images_from(form)
            return await run_in_threadpool(ingest, device, event, segment, sensor, km, lat, lon, accuracy,
                                           evidence, sequence, located)

    async def images_from(form):
        files = [item for name, item in form.multi_items() if name in ("image", "images")]
        evidence = []
        for file in files:
            if not isinstance(file, UploadFile):
                raise HTTPException(422, "Image file expected")
            raw = await file.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise HTTPException(413, "Image exceeds 5 MiB")
            evidence.append(raw)
        return evidence

    def ingest(device, event, segment, sensor, km, lat, lon, accuracy, evidence, sequence, located=None):
        photos = []
        for raw in evidence:
            try:
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format not in ("JPEG", "PNG", "WEBP") or image.width * image.height > 16_000_000:
                        raise ValueError()
                    image.load()
                    output = io.BytesIO()
                    image.convert("RGB").save(output, "JPEG", quality=90)
                    try:
                        verdict = analyze(image, sensor)
                    except Exception:
                        verdict = dict(label=None, confidence=None, description="Unconfirmed, inspect",
                                       is_defect=None, source="model_error")
            except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                raise HTTPException(422, "Unreadable or unsupported image")
            photos.append((hashlib.sha256(raw).hexdigest(), output.getvalue(), verdict))

        new_files = []
        try:
            with db() as conn:
                now = simulation_time(conn)
                existing = conn.execute("SELECT * FROM sightings WHERE device=? AND event=?", (device, event)).fetchone()
                if existing:
                    if (segment, km, sensor) != tuple(existing[k] for k in ("segment", "km", "sensor")):
                        raise HTTPException(409, "Event metadata does not match original")
                    report = existing["report"]
                else:
                    received = int(wall())
                    candidate = None
                    if SENSORS[sensor] != "Critical":
                        candidates = conn.execute(
                            "SELECT * FROM reports WHERE segment=? AND priority!='Critical' "
                            "AND status IN ('SCHEDULED','ESCALATED') ORDER BY updated DESC", (segment,)
                        ).fetchall()
                        for row in candidates:
                            recent = conn.execute(
                                "SELECT km,lat,lon,accuracy FROM sightings WHERE report=? AND received BETWEEN ? AND ?",
                                (row["id"], received-600, received)
                            ).fetchall()
                            if any(same_spot(km, lat, lon, accuracy, s) for s in recent):
                                candidate = row
                                break
                    if candidate:
                        report = candidate["id"]
                        priority = min((candidate["priority"], SENSORS[sensor]), key=PRIORITY.get)
                        canonical = sensor if priority != candidate["priority"] else candidate["sensor"]
                        conn.execute("UPDATE reports SET updated=?,priority=?,sensor=?,created=? WHERE id=?",
                                     (now, priority, canonical, now if priority != candidate["priority"]
                                      else candidate["created"], report))
                        if priority != candidate["priority"]:
                            conn.execute("UPDATE reports SET start=NULL,end=NULL,crew=NULL WHERE id=?", (report,))
                    else:
                        report = uuid.uuid4().hex[:12]
                        conn.execute("INSERT INTO reports VALUES(?,?,?,?,?,?,?,'ESCALATED',NULL,NULL,NULL)",
                                     (report, segment, km, SENSORS[sensor], sensor, now, now))
                    conn.execute("INSERT INTO sightings VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (device, event, report, segment, km, sensor, lat, lon, accuracy, now, sequence, received))
                    audit(conn, "merged" if candidate else "created", {"event": event, "sensor": sensor, "location": located or "as reported"},
                          report, device)
                stored = False
                for digest, jpeg, verdict in photos:
                    if conn.execute("SELECT 1 FROM images WHERE device=? AND event=? AND digest=?",
                                    (device, event, digest)).fetchone():
                        continue
                    count = conn.execute("SELECT COUNT(*) FROM images WHERE device=? AND event=?", (device, event)).fetchone()[0]
                    if count >= 2:
                        raise HTTPException(409, "Two images already stored for this sighting")
                    image_id = uuid.uuid4().hex
                    path = root / "images" / f"{image_id}.jpg"
                    new_files.append(path)
                    path.write_bytes(jpeg)
                    conn.execute("INSERT INTO images VALUES(?,?,?,?,?,?)",
                                 (image_id, device, event, report, digest, json.dumps(verdict)))
                    audit(conn, "evidence analyzed", {"image": image_id, **verdict}, report, device)
                    stored = True
                if stored:
                    audit(conn, "verification", verification(conn, report), report, device)
                replan(conn)
                result = detail(conn, report)
            return result
        except Exception:
            for path in new_files:
                path.unlink(missing_ok=True)
            raise

    @app.get("/reports", dependencies=[Depends(auth)])
    def reports():
        with db() as conn:
            rows = replan(conn)["jobs"] + [dict(r) for r in conn.execute(
                "SELECT * FROM reports WHERE status IN ('CLOSED','DISMISSED')")]
            for row in rows:
                row["verification"] = verification(conn, row["id"])
            return sorted(rows, key=lambda r: (PRIORITY[r["priority"]], -r["updated"]))

    @app.get("/reports/{report_id}", dependencies=[Depends(auth)])
    def get_report(report_id: str):
        with db() as conn:
            replan(conn)
            return detail(conn, report_id)

    @app.patch("/reports/{report_id}", dependencies=[Depends(inspector)])
    def dispose(report_id: str, change: Disposition):
        name, note = change.inspector.strip(), change.note.strip()
        if change.action not in ("close", "dismiss") or not name or not note:
            raise HTTPException(422, "Close or dismiss with inspector name and note")
        with db() as conn:
            row = detail(conn, report_id)
            if row["status"] not in ACTIVE:
                raise HTTPException(409, "Report already resolved")
            status = {"close": "CLOSED", "dismiss": "DISMISSED"}[change.action]
            conn.execute("UPDATE reports SET status=? WHERE id=?", (status, report_id))
            audit(conn, status.lower(), {"note": note, "previous_status": row["status"]}, report_id, name)
            replan(conn)
            return detail(conn, report_id)

    @app.get("/images/{image_id}", dependencies=[Depends(auth)])
    def image(image_id: str):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM images WHERE id=?", (image_id,)).fetchone():
                raise HTTPException(404, "Image not found")
        return FileResponse(root / "images" / f"{image_id}.jpg", media_type="image/jpeg",
                            headers={"Cache-Control": "private, no-store"})

    @app.get("/schedule", dependencies=[Depends(auth)])
    def schedule():
        with db() as conn:
            return replan(conn)

    @app.patch("/clock", dependencies=[Depends(inspector)])
    def clock(change: Clock):
        with db() as conn:
            if change.timestamp is None:
                conn.execute("DELETE FROM settings WHERE key='clock'")
            else:
                conn.execute("INSERT OR REPLACE INTO settings VALUES('clock',?)", (str(change.timestamp),))
            audit(conn, "simulation clock", {"timestamp": change.timestamp}, actor="inspector")
            return replan(conn)

    def expire(conn, now):
        rows = conn.execute("SELECT id FROM devices WHERE online=1 AND received<=?", (now-60,)).fetchall()
        for row in rows:
            conn.execute("UPDATE devices SET online=0 WHERE id=?", (row["id"],))
            audit(conn, "heartbeat missing", {"device": row["id"]})

    @app.post("/heartbeat", dependencies=[Depends(auth)])
    def heartbeat(pulse: Heartbeat):
        with db() as conn:
            now = int(wall())
            expire(conn, now)
            previous = conn.execute("SELECT * FROM devices WHERE id=?", (pulse.device_id,)).fetchone()
            if previous is None or not previous["online"]:
                audit(conn, "heartbeat restored", {"device": pulse.device_id})
            for key_name in ("controller", "camera"):
                value = getattr(pulse, key_name)
                if previous is None or value != previous[key_name]:
                    audit(conn, "component state", {"device": pulse.device_id, "component": key_name, "healthy": value})
            conn.execute("INSERT OR REPLACE INTO devices VALUES(?,?,1,?,?,?,?)", (
                pulse.device_id, now, pulse.queue_age, pulse.queue_count, pulse.controller, pulse.camera))
        return {"received": now}

    @app.get("/fleet", dependencies=[Depends(auth)])
    def fleet():
        with db() as conn:
            now = int(wall())
            expire(conn, now)
            return [dict(r, age=now-r["received"]) for r in conn.execute("SELECT * FROM devices")]

    @app.post("/analyze", dependencies=[Depends(auth)])
    async def analyze_image(request: Request):
        from starlette.concurrency import run_in_threadpool
        sensor = request.query_params.get("sensor", "")
        if sensor not in SENSORS:
            raise HTTPException(422, "Invalid sensor query parameter")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > LIMIT:
                raise HTTPException(413, "Image exceeds 5 MiB")
            raw.extend(chunk)
        def verify():
            try:
                with Image.open(io.BytesIO(raw)) as picture:
                    if picture.format not in ("JPEG", "PNG", "WEBP") or picture.width*picture.height > 16_000_000:
                        raise ValueError()
                    picture.load()
                    result = analyze(picture, sensor)
                    if request.query_params.get("annotate") == "1":
                        import base64
                        from ml import vision
                        heuristic, details, jpeg = vision.annotate(picture)
                        result = dict(result, opencv=heuristic, details=details,
                                      annotated=base64.b64encode(jpeg).decode())
                    return result
            except (ValueError, UnidentifiedImageError, OSError, Image.DecompressionBombError):
                raise HTTPException(422, "Unreadable or unsupported image")
        return await run_in_threadpool(verify)

    static = Path(os.getenv("RAILWATCH_DASHBOARD", "dashboard/dist"))
    if (static / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static, html=True), name="dashboard")
    return app

app = create_app()
