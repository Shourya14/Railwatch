# RailWatch

RailWatch is a simulation of rail defect reporting and repair planning. An Arduino sends short sensor frames to an Android phone over an HC-05. The phone captures a rear photo and GPS when available, saves each event in a local Room queue, and uploads to FastAPI. The dashboard shows evidence, simulated rail blocks, train holds, and crew assignments. Named inspectors record dispositions. No connection to railway signalling or dispatch is included.

## Update an existing RailWatch installation

1. Stop the server with Ctrl+C in its CMD window. Copy this release's `backend/main.py` over the same file in your existing RailWatch folder, then restart the server from that folder. This keeps the existing database and photos.
2. Stop inspection in older RailWatch apps. Install `android/RailWatch-Events.apk` and open **RailWatch Events**. Enter the same server URL, API key, device ID, and BLE address. Turn BLE on and Mock off for hardware testing.
3. Trigger a gap, let the sensor clear, then trigger another gap or an obstruction at the same spot. Each event appears as a separate report under **Command** with its own evidence. A continuous sensor condition remains one event until it clears.

## Start the backend and dashboard

From the project root, copy `.env.example` to `.env`, set two distinct secrets, and run:

```sh
docker compose up --build
```

Open **http://localhost:8000**. Enter the device API key to view reports. Enter the inspector key to close or dismiss a report or set the simulated clock. The Swagger API is at **http://localhost:8000/docs**. Compose persists photos and SQLite in the `railwatch-data` volume.

To run without Docker, build the dashboard with Node.js 22 and launch FastAPI with Python 3.12:

```sh
(cd dashboard && npm ci && npm run build)
python -m venv .venv
. .venv/bin/activate
pip install -r backend/requirements.txt
export RAILWATCH_API_KEY=local-device-key
export RAILWATCH_INSPECTOR_KEY=local-review-key
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

For live frontend development, keep FastAPI running and use `npm run dev` from `dashboard/`. The Vite development server proxies API requests to port 8000.

## Post a report without a phone

Use the API key configured above. Replace `sample.jpg` with your own JPEG or use the supplied `docs/demo-rail.jpg` from the original dashboard. The values below describe a simulated location.

```sh
export RW_URL=http://localhost:8000
export RW_KEY=local-device-key
curl -fsS "$RW_URL/health"
curl -fsS -X POST "$RW_URL/reports" -H "X-API-Key: $RW_KEY" \
  -F image=@docs/demo-rail.jpg -F 'segment=North Line' -F km=12.4 \
  -F sensor=IR_GAP -F lat=18.5204 -F lon=73.8567 -F accuracy=6 \
  -F device_id=demo-car -F client_event_id=first-demo -F sequence=42
curl -fsS "$RW_URL/reports" -H "X-API-Key: $RW_KEY"
curl -fsS "$RW_URL/reports/REPORT_ID" -H "X-API-Key: $RW_KEY"
curl -fsS "$RW_URL/schedule" -H "X-API-Key: $RW_KEY"
curl -fsS "$RW_URL/heartbeat" -H "X-API-Key: $RW_KEY" \
  -H 'Content-Type: application/json' -d '{"device_id":"demo-car","queue_count":0}'
curl -fsS -X PATCH "$RW_URL/reports/REPORT_ID" -H 'X-API-Key: local-review-key' \
  -H 'Content-Type: application/json' \
  -d '{"action":"close","inspector":"Demo Inspector","note":"Simulated repair checked."}'
```

Replace `REPORT_ID` with the full ID returned by POST and the sample inspector key with your key. Replay the photo POST with the same device and event ID to verify idempotency. A distinct critical event ID creates its own report even at the same GPS location. Noncritical repeat sightings can still merge into an active noncritical report within ten minutes. A missing camera or GPS fix leaves the hazard report visible with missing evidence.

## Your car sketch (`firmware/RailWatch-Car`)

`RailWatch-Car.ino` is your sketch with RailWatch events added. It uses the updated motor pulse timing, mirrored right motor, manual commands, sensor logic and pin assignments from the supplied car sketch. It also sends RailWatch events over HC-05. Without it the phone receives only your text status lines, which it ignores, so no report would ever be created.

| What the car sees | Line sent to the phone |
|---|---|
| Either IR sensor loses the track (auto mode stops the car) | `IR_GAP,seq,crc` |
| Ultrasonic reads 20 cm or less | `IR_OBSTRUCTION,seq,crc` (the app's name for an obstruction sensor; here it is your ultrasonic) |
| Every 5 seconds | `HB,seq,crc` |

An event is sent once per episode, after the condition has held for 100 ms, and again only after it has cleared. A car that stays stopped at a gap sends one `IR_GAP`, not a stream. Gap events arm after both IR sensors have seen the track once, or after 30 s, so powering the car on while it is off the rail does not raise a false critical (a dead IR sensor still raises one after 30 s). Set `LEGACY_STATUS` to 0 to stop sending your 300 ms text line.

For manual control from a Bluetooth serial terminal, use `M` (manual stop), `F/B/L/R/S` (movement/stop), `A` (auto) and `1–9` (speed). RailWatch receives reports and heartbeats. The terminal is the command interface, and you should disconnect it before starting RailWatch on the same HC-05 link. Manual direction commands remain active until changed or stopped, with obstacle blocking on manual forward. The car starts in auto mode.

Upload `firmware/RailWatch-Car/RailWatch-Car.ino` from source for this version. The bundled HEX and the alternate analog sketch predate this merge. The existing Android APK supports the event protocol.

Assumption to confirm: **either** IR sensor losing the track counts as a gap, because your code stops the car in that case. If one-sided loss should mean something else (a curve, a derailment), change the `IR_GAP` condition in `loop()`.

`firmware/test` runs the sketch on your PC with scripted sensor behaviour (`python -m pytest firmware/test`, needs g++) and checks every frame with the same CRC and parsing rules as the phone app. This tests the logic only; it is not a compile for the Uno or a test of real sensors.

## Confirmed defects vs sensor-only alerts

A report is a **Confirmed defect** only when a sensor reading and a photo verdict agree on the type: `IR_GAP` with a rail gap, `IR_OBSTRUCTION` or `UV_OBJECT` with an obstruction. Otherwise it is **Sensor only**: the dashboard says so, the API returns `verification.state`, and the audit log records each check. Sensor-only reports are **not** discarded or downgraded. They stay active, scheduled and blocking, because a camera miss (night, glare, wrong angle, motion blur) must never hide a real IR hazard. Only a named inspector can dismiss one, with a note.

## Using your own rail photos (OpenCV check)

With no trained model, every uploaded photo is checked by `ml/vision.py`, a classical OpenCV heuristic: a dark band across the rail means a possible **gap**, a compact high-contrast blob means a possible **obstruction**. It can confirm a *possible* defect or say "Unconfirmed, inspect". It never says "no defect", so a sensor event is never silenced. It has not been validated: treat it as a demo aid until you have measured it on your own photos.

1. **Try photos:** open the dashboard's **Photo check** page, choose a photo and the sensor, and see the verdict with the region inspected (blue), gap band (red) and blob (orange) drawn on it. Nothing is reported or scheduled from that page.
2. **Tune on your photos:** sort them into folders named `rail_gap/`, `obstruction/` and `no_defect/` (include plenty of no-defect shots, taken with the phone in its real mounting position), then run:

   ```sh
   python -m ml.calibrate path/to/photos --annotate out/
   ```

   It prints each class's score range, how often the current thresholds flag each class, and suggests thresholds. Look at the pictures in `out/`: if the blue box is not on the rail, pass `--roi x0,y0,x1,y1` (fractions of the frame, e.g. `--roi 0.25,0.4,0.75,1.0`). Add `--write` to save the result to `ml/vision_config.json`, which the backend picks up automatically on the next restart or request. If the tool warns that the classes overlap, OpenCV cannot separate them on your photos and you need the trained model route (`docs/MODEL.md`).
3. **Send photos as reports** (to see them on the dashboard and schedule), with the existing endpoint:

   ```sh
   curl -X POST $RW_URL/reports -H "X-API-Key: $RW_KEY" -F image=@photo.jpg \
     -F segment="North Line" -F km=12.4 -F sensor=IR_GAP -F lat=18.5204 -F lon=73.8567 \
     -F device_id=test-phone -F client_event_id=test-001
   ```

   Use a new `client_event_id` for each photo.

Known weaknesses: sleepers (cross ties) can look like a gap band, shadows and wet rail can look like a blob, and the thresholds depend on your lighting and phone mounting angle.

## Heartbeat alerts

On every dashboard page, a red banner appears for each car whose phone heartbeat has been missing for 60 seconds, and for each car whose phone is online but whose Arduino heartbeat is missing. These banners cannot be dismissed. They clear only when the heartbeat returns, and the server writes the loss and recovery to the audit log. A car that has never sent a heartbeat has no banner, because the server does not know it exists.

## Segments and late criticals

Reports must name a known segment (`North Line`, `East Spur`, `West Loop`, defined with the simulated timetable in `backend/scheduler.py`). A GPS fix that snaps to the track sets the segment automatically; otherwise an unknown name returns 422 listing the valid names. A scheduled critical that would start more than a minute beyond its 15-minute target is shown as **Late +N min** on the dashboard, exposed as `late_s` in the API, and recorded once as a `critical delayed` audit entry. Late means crews are short: add crews or shifts in `scheduler.py`.

## Turning on ML verification

Until a trained model is loaded, every report shows a **"No trained-model verification"** notice in its Evidence panel (the OpenCV heuristic below still runs) and `/health` says `no model`. Reports, scheduling and line blocks are unaffected. To enable it: train a checkpoint (see `docs/MODEL.md`, you need your own labelled phone photos), save it as `models/railwatch.pt`, and set in `.env`:

```sh
INSTALL_ML=true
RAILWATCH_MODEL=/models/railwatch.pt
```

Then run `docker compose up --build`. This installs CPU-only PyTorch (a few hundred MB) and mounts `./models` read-only. Check `curl $RW_URL/health` shows `model configured`. A model that fails on an image is shown as a model failure, not a verdict.

## Location from GPS

When a report carries GPS, the server snaps it to the nearest point on `backend/track.json` (within `snap_radius_m`, default 150 m) and uses that segment and kilometre instead of the values typed in the app. The typed values are kept in the audit entry. Outside the radius, or without GPS, the typed values are used. Noncritical repeat sightings merge only when GPS fixes are within 25 m plus each fix's accuracy (each capped at 25 m); reports without GPS still merge on identical kilometre. The shipped `track.json` is a **simulated placeholder** laid out around the demo coordinates: replace it with surveyed km-marker points (lat, lon, km) for your route, or point `RAILWATCH_TRACK` at your own file.

## Photos around each event

While inspection runs, the app keeps the last ~8 preview frames (one every 200 ms) in memory. When a sensor event arrives it attaches the frame from about 250 ms earlier (`LEAD_MS` in `InspectionService.kt`, tune it for your car's speed and Bluetooth delay) plus a fresh photo taken after the event. Both upload with the report; the server analyses both and shows the most severe verdict. If a phone cannot run preview analysis and photo capture together, the app falls back to the single post-event photo. The local queue schema moved to version 2, with a migration that keeps queued events.

## Run the Android app

Open `android/` in Android Studio with JDK 17 and Android SDK 35, or run `./gradlew assembleDebug` from that directory. The app targets Android 35 and requires Android 8 or later. The supplied `android/RailWatch-Mobile-debug-BEFORE-change2.apk` was built **before** the photo-buffer change and does not contain it. Build a new debug APK from the source (`./gradlew assembleDebug`, output under `android/app/build/outputs/apk/debug/`) to get it. An emulator can access the host service at `http://10.0.2.2:8000`. A physical phone on the same network uses the computer's LAN address. Plain HTTP is enabled for the local demo. Use HTTPS for deployed environments.

1. Enable mock mode, enter the server address and device key, then start inspection and grant camera and location permissions. Press **Mock IR GAP** and open Command on the dashboard.
2. Turn on airplane mode, press a mock trigger, and verify the item stays queued. Restore networking, leaving inspection running, and wait for a retry or press **Retry queued uploads**. Restarting inspection also resumes the saved queue.
3. For hardware mode, pair the HC-05 in Android Settings, enter its MAC address in uppercase, disable mock mode and start inspection. Android 12 and later requires Bluetooth Connect permission. Turn on phone location for GPS.
4. Keep the foreground inspection service running. If Android or the user stops it, reopen the app and start it again. The GPS provider requires Google Play services. Devices without a location fix still send a hazard report.

## Model and phase checks

- [Phases and verification](docs/PHASES.md)
- [Dataset, training and evaluation](docs/MODEL.md)
- [Firmware wiring and onboard camera](docs/HARDWARE.md)
- [Failure modes and acceptance tests](docs/SAFETY.md)

Run the automated backend and scheduler checks from the project root with `pip install pytest httpx` and `python -m pytest -q`.
