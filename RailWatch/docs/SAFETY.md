# Phase 7 · Failure modes and acceptance tests

## Failure modes

| Failure | Detection | Simulation response |
| --- | --- | --- |
| Sensor misses a reference defect | Compare independent bench ground truth with emitted events | Record missed detection, review threshold and placement, and repeat the controlled run. A missed trigger creates no automatic report. |
| Phone dies or service stops | Server sees no phone heartbeat for 60 seconds | Mark the device offline and write a fleet audit event. Open simulated blocks remain. |
| Bluetooth link drops | Android socket read fails or controller heartbeat expires | Reconnect and surface controller status. Phone and controller health are reported independently. The Uno has no retransmission buffer for disconnection. |
| Network drops | Phone upload and heartbeat calls fail | Store captured events in Room, retry with exponential backoff, keep stable event IDs, and show pending uploads on the phone. |
| Model misclassifies or checkpoint fails | Inspect evidence, compare with ground truth, and track error cases | Keep the live report. IR may only be confirmed or marked unconfirmed by analysis. A named inspector records a note to close or dismiss. |
| Duplicate reports or repeated IR triggers | Device event ID, CRC, five-second debounce and ten-minute merge | Replays are idempotent, repeat sightings add evidence, and stronger priority is retained. |
| Wrong clock or timezone | Compare system UTC and dashboard IST with a reference clock | Review clock changes in the audit log. Reset the demo clock and verify the timetable. Fleet ages use server real time. |
| Camera fails or GPS unavailable | Check the status screen and defect evidence | Upload the sensor report with available metadata and show missing evidence. |
| No suitable crew | Scheduler cannot reserve a conflict-free window | Mark ESCALATED. Unresolved criticals maintain their simulated segment block. |
| Database or photo storage unavailable | Health request or upload fails | Keep the phone event queued. Restore storage, verify integrity, and replay the event. |

## Acceptance test plan

| # | Scenario | Expected result |
| --- | --- | --- |
| 1 | Health endpoint | Returns simulation status and responds with a usable database. |
| 2 | Upload JPEG with valid sensor and GPS | A report contains a sighting and retrievable JPEG. |
| 3 | Resend same device and event ID | One sighting and one copy of identical evidence. |
| 4 | Different event ID at same segment and km within ten minutes | One active report contains both sightings. |
| 5 | Repeat after merge window | A separate report is created. |
| 6 | Add camera photo by sequence | The matching sighting gains the extra evidence. |
| 7 | Send camera evidence before phone report | Returns 404 so the sender can retry. |
| 8 | Send invalid key | Protected report endpoints return 401. |
| 9 | Use device key to dismiss | Return 403 and keep the report active. |
| 10 | Submit inspector name with a blank note | Return 422. |
| 11 | Close an active critical with review credentials | Audit records a named disposition and removes the block once the last critical is resolved. |
| 12 | Upload a text file named JPEG | Return 422 without creating a report. |
| 13 | Upload a photo larger than 5 MiB | Return 413. |
| 14 | Report a critical at 02:00 IST | Simulated slot starts at 02:15 if a crew is available. |
| 15 | Submit simultaneous criticals on one segment | Reserved repair windows do not overlap. |
| 16 | Submit a critical before a lower-priority repair starts | Critical is planned first. Any lower-priority move is logged. |
| 17 | Remove all eligible crews | Critical remains ESCALATED and the segment remains blocked. |
| 18 | Submit a High report around a train event | The repair avoids the train movement with a ten-minute buffer. |
| 19 | Stop phone heartbeats | The server marks it offline after 60 seconds and records the change. |
| 20 | Restore phone heartbeats | Fleet returns online and records the recovery. |
| 21 | Blank image with an IR event | Unconfirmed indication, active critical, and simulated block. |
| 22 | Capture on the phone in airplane mode and restart the app | Pending capture is retained and uploads after networking returns. |
| 23 | Cancel network during response to an upload | Automatic retry safely reuses the same event ID. |
| 24 | Send valid and bad CRC serial frames from an Uno | Valid frame produces a report. Bad CRC is ignored. |
| 25 | Press the same mock trigger twice within five seconds | One phone event is accepted during the debounce period. |
| 26 | Pair, disconnect and reconnect HC-05 | App reports controller loss and resumes valid input when connected. |
| 27 | Open dashboard and send one new critical | Browser displays the report, block and alert within ten seconds on a working local connection. |
| 28 | Review evidence and export results | Photo, GPS, disposition and audit display, and a CSV downloads. |
| 29 | Freeze the clock at night and manually return to real time | Timetable changes in IST, changes are logged, and heartbeat age follows real time. |
| 30 | Unavailable camera or GPS on the phone | The sensor report still uploads and detail displays missing evidence. |
| 31 | Run test references in shade and sunlight | Record detection and miss rates with an independent reference log. |

## Threat checks and deployment work

- API keys are compared in constant time, the inspector key gates disposition and clock changes, and the dashboard sends keys in headers. Shared keys are appropriate for a restricted demo and do not independently establish the inspector’s identity. Before broader deployment, implement per-user and per-device credentials, role separation, revocation and rotation.
- The upload path bounds the request and each file, limits decoded pixel count, checks actual image format with Pillow, and rewrites photos as JPEG under generated IDs. Add request rate limits, quotas, disk monitoring, retention and backup restore drills before serving multiple devices.
- Keep prototype endpoints on a restricted network. Use HTTPS and review CORS, storage access, and secret handling before enabling remote access. The Android debug app allows local cleartext for the demo.
- SQLite and the audit table support traceability in the demo. Add independently protected audit retention, reliable alert escalation, and restart/power-loss tests for deployments.
- Validate false negatives and false positives with representative trials, assess Bluetooth and coverage gaps, calibrate GPS and time, test worker and train data quality, and perform independent railway safety review. Operational procedures, signalling integration, access permissions and certification require qualified railway authorities.
