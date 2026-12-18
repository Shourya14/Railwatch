# Phased delivery

The uploaded ZIP contained the original dashboard. The APK was the compiled WebView prototype. The separately referenced `railwatch-v2.html` was absent, so the scheduler uses the rules in the PDF and the original dashboard’s segment names with a new simulated timetable.

| Phase | Delivered | Verification |
| --- | --- | --- |
| 1 · Backend and shared storage | FastAPI, SQLite, image storage, authentication, audit events and Docker configuration | Automated API workflow includes upload, download, idempotency, repeat sightings, expiry and inspector review. Docker image built and served the health endpoint and dashboard. |
| 2 · Android | Native Kotlin, CameraX, GPS, HC-05 protocol, Room queue, mock controls and heartbeat | Debug APK built and signature verified. On-device capture and airplane-mode acceptance checks remain open. |
| 3 · ML | MobileNetV3 preparation, training, evaluation, TorchScript inference and conservative fallback | A synthetic dataset passed preparation, one training epoch and evaluation. See `ML-synthetic-smoke.json` for pipeline output only. Rail-5k and reviewed car photos are needed for genuine evaluation. |
| 4 · Scheduler | Critical-first planning, on-call crew, train buffer, escalations and held trains | All four requested scheduler cases pass. |
| 5 · Dashboard | React/Vite, themes, authenticated evidence, GPS map, schedule, fleet, CSV and simulation clock | A multipart test upload appeared in Chromium in about 5.4 seconds, with a new critical alert and simulated line block. The browser check also covered disposition, schedule, fleet, export and mobile layout. |
| 6 · Firmware | Uno sketch, CRC and sequence framing, calibration and optional Wi-Fi camera contract | Arduino Uno sketch compiled, and the bundle includes the resulting Uno HEX image. Android parser accepted valid gap and heartbeat frames and discarded corrupt input in a JVM check. Physical checks require bench hardware. |
| 7 · Safety and hardening | Failure-mode analysis, upload checks and 31 acceptance scenarios | Automated and browser results are recorded above. Field trials and railway safety review remain required. |
