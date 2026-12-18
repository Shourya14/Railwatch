#include <SoftwareSerial.h>
#include <stdint.h>

SoftwareSerial hc05(10, 11);  // Arduino RX, TX
const bool UV_ENABLED = false;
const unsigned long STABLE_MS = 50;
const unsigned long HEARTBEAT_MS = 5000;
const char *NAMES[] = {"IR_GAP", "IR_OBSTRUCTION", "UV_OBJECT"};

struct Sensor {
  uint8_t pin;
  int threshold;
  bool activeHigh;
  bool reading;
  bool stable;
  unsigned long changed;
};
Sensor sensors[] = {{A0, 512, false, false, false, 0},
                    {A1, 512, false, false, false, 0},
                    {A2, 512, true, false, false, 0}};
uint32_t sequence = 0;
unsigned long lastHeartbeat = 0;
bool monitor = false;

uint8_t checksum(const char *text) {
  uint8_t value = 0;
  while (*text) {
    value ^= (uint8_t)*text++;
    for (int i = 0; i < 8; ++i) {
      value = (value << 1) ^ ((value & 0x80) ? 0x07 : 0);
    }
  }
  return value;
}

void emit(const char *type, bool corrupt = false) {
  char payload[36], frame[44];
  snprintf(payload, sizeof(payload), "%s,%lu", type, (unsigned long)++sequence);
  unsigned int crc = checksum(payload) ^ (corrupt ? 0xFF : 0);
  snprintf(frame, sizeof(frame), "%s,%02X", payload, crc);
  hc05.println(frame);
  if (monitor) Serial.println(frame);
}

void setup() {
  Serial.begin(115200);
  hc05.begin(9600);
  Serial.println(F("m=monitor g=gap o=obstruction u=UV x=bad CRC r=raw t/i/y=learn thresholds"));
}

void console() {
  if (!Serial.available()) return;
  const char command = Serial.read();
  switch (command) {
    case 'm': monitor = !monitor; break;
    case 'g': emit(NAMES[0]); break;
    case 'o': emit(NAMES[1]); break;
    case 'u': emit(NAMES[2]); break;
    case 'x': emit(NAMES[0], true); break;
    case 'r':
      for (auto &sensor : sensors) Serial.println(analogRead(sensor.pin));
      break;
    case 't': case 'i': case 'y': {
      // Store midpoint of one background and one reference reading on successive presses.
      static int background[] = {-1, -1, -1};
      const int index = command == 't' ? 0 : command == 'i' ? 1 : 2;
      auto &sensor = sensors[index];
      int value = analogRead(sensor.pin);
      if (background[index] < 0) {
        background[index] = value;
        Serial.println(F("Background saved. Present reference and press the same key."));
      } else {
        if (abs(value - background[index]) < 40) {
          Serial.println(F("Calibration rejected: reference too close to background."));
        } else {
          sensor.threshold = (value + background[index])/2;
          sensor.activeHigh = value > background[index];
          Serial.print(F("Threshold: "));
          Serial.println(sensor.threshold);
          Serial.print(F("Active high: "));
          Serial.println(sensor.activeHigh);
        }
        background[index] = -1;
      }
      break;
    }
  }
}

void loop() {
  console();
  const unsigned long now = millis();
  for (int i = 0; i < (UV_ENABLED ? 3 : 2); ++i) {
    auto &sensor = sensors[i];
    const int raw = analogRead(sensor.pin);
    const bool reading = sensor.activeHigh ? raw >= sensor.threshold : raw < sensor.threshold;
    if (reading != sensor.reading) { sensor.reading = reading; sensor.changed = now; }
    if (sensor.stable != reading && now - sensor.changed >= STABLE_MS) {
      sensor.stable = reading;
      if (reading) emit(NAMES[i]);
    }
  }
  if (now - lastHeartbeat >= HEARTBEAT_MS) {
    lastHeartbeat = now;
    emit("HB");
  }
}
