# Phase 6 · Arduino and camera

The sketch targets an Arduino Uno with analog-output IR sensors. Work on an isolated bench rig. Flash `firmware/RailWatch/RailWatch.ino` with the Uno board selected. Set `UV_ENABLED` only with a compatible, calibrated optional sensor.

| Device | Arduino Uno connection |
| --- | --- |
| IR gap analog output | A0 |
| IR obstruction analog output | A1 |
| Optional UV analog output | A2 |
| HC-05 TXD | D10, Arduino SoftwareSerial RX |
| HC-05 RXD | D11 through a divider. Use 1 kΩ between D11 and RXD and 2 kΩ between RXD and ground to reduce 5 V to about 3.3 V |
| Ground | Common ground across Arduino, sensors, and HC-05 |
| Supply | Check each module’s voltage rating. Use 5 V only on a breakout specified to accept it. A bare HC-05 requires 3.3 V |

The HC-05 data UART uses 9600 baud. The USB serial monitor uses 115200 baud. A sensor transition must remain stable for 50 ms before sending an event. Frames take the form `TYPE,sequence,CRC\r\n`. Compute CRC-8 with polynomial 0x07 and initial value 0x00 over the ASCII bytes of `TYPE,sequence`, then send two uppercase hexadecimal digits. Sequence counts all frames and resets on controller reboot. Heartbeats carry `HB` as their type and are sent every five seconds.

In the serial monitor press `m` to echo frames. Press `g`, `o`, or `u` to emit test frames and `x` to emit a corrupt gap frame. In hardware mode the phone accepts valid frames and discards the corrupt frame. Repeated events of the same type within five seconds are debounced.

## Calibrate in sunlight and shade

1. Set up a representative rail and physical reference conditions on the bench. Use `r` to record multiple raw readings for normal and reference conditions in each lighting condition.
2. Use `t` for gap, `i` for obstruction, or `y` for UV. Press once with the normal condition and once with the reference to set and print the midpoint and polarity. If readings overlap under the tested conditions, revise placement or sensor selection.
3. Repeat for other light conditions, including transitions. After choosing settings that hold across conditions, update the sketch thresholds and polarities and reflash. The serial calibration runs in RAM and resets at power-off.
4. Exercise intermittent triggers near each threshold and at representative cart speeds. Compare known conditions with received event logs.

## Optional onboard photo

The phone is the primary camera. Use a Wi-Fi-capable auxiliary module for a second angle after identifying the board and checking voltages. An auxiliary MCU can listen to a level-shifted copy of Arduino D11 at 9600 baud. It should validate the CRC, take a photo on an event, and keep the sequence number. It can connect to the phone hotspot and upload the JPEG by Wi-Fi. Keep the HC-05 link for short serial event and heartbeat frames.

```sh
curl -fsS "$RW_URL/reports" -H "X-API-Key: $RW_KEY" \
  -F camera_only=true -F device_id=demo-car -F sequence=42 -F image=@auxiliary.jpg
```

Use the same device ID as the phone. If the phone report has not arrived, keep the JPEG and retry on 404. The backend matches one sighting for that device and sequence within ten minutes of server receipt. An ambiguous sequence returns 409 and should be inspected manually. The auxiliary camera and phone share a maximum of two distinct images per sighting. The server analyses both and shows the most severe verdict. A Wi-Fi camera can report its readiness to `POST /heartbeat` every 15 seconds under its own ID, such as `demo-car-aux`, with `camera:true`; loss of that device heartbeat appears in Fleet health. The camera board's driver and sender must be implemented for the specific module.
