#include <SoftwareSerial.h>

// L298N motor inputs. Leave ENA and ENB jumper caps installed (motors always enabled).
// Left motor  = IN1/IN2, right motor = IN3/IN4.
const int IN1 = 10;
const int IN2 = 8;
const int IN3 = 9;
const int IN4 = A1;

// Sensors
const int IR_LEFT = 4;     // LOW = object/track detected
const int IR_RIGHT = 12;   // LOW = object/track detected
const int TRIG = 6;        // ultrasonic
const int ECHO = 7;

// Indicators
const int BUZZER = 13;
const int GREEN_LED = A3;
const int RED_LED = A2;

// HC-05 Bluetooth: HC-05 TX -> pin 2, HC-05 RX -> pin 3 (through a 1k/2k voltage divider)
SoftwareSerial bt(2, 3);

const float STOP_DISTANCE_CM = 20.0;
const int LEFT_DIR = 1;
const int RIGHT_DIR = -1;   // Mirrored right motor.
const int PERIOD_MS = 100;
const int LEFT_PERCENT = 40;
const int RIGHT_PERCENT = 100;
int onMs = 25;

bool autoMode = true;
char cmd = 'S';
int wantLeft = 0;
int wantRight = 0;

// ---------------------------------------------------------------------------
// RailWatch events share the Bluetooth link with manual commands and status text.
// Events go to the phone as one line each: TYPE,seq,crc  (for example IR_GAP,12,A3)
//   IR_GAP          track lost under either IR sensor (auto mode stops the car)
//   IR_OBSTRUCTION  the ultrasonic sensor sees something within STOP_DISTANCE_CM
//                   (the phone app calls this "IR_OBSTRUCTION"; here it is your ultrasonic)
//   HB              heartbeat every 5 s so the dashboard knows the controller is alive
// ---------------------------------------------------------------------------
#define LEGACY_STATUS 1                      // 1 = keep your 300 ms text status line (the phone ignores it)
const unsigned long STABLE_MS = 100;         // a condition must hold this long before an event is sent
const unsigned long HEARTBEAT_MS = 5000;
const unsigned long ARM_FALLBACK_MS = 30000; // gap events arm once both IR have seen track, or after this long

uint32_t sequence = 0;
unsigned long lastHeartbeat = 0;
bool trackSeen = false;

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

void emit(const char *type) {
  char payload[36], frame[44];
  snprintf(payload, sizeof(payload), "%s,%lu", type, (unsigned long)++sequence);
  snprintf(frame, sizeof(frame), "%s,%02X", payload, checksum(payload));
  bt.println(frame);
}

// Fires once per episode: the condition must be stable for STABLE_MS, and it re-arms only after
// the condition has been false for STABLE_MS. A stopped car at a gap sends one event, not a stream.
struct Latch {
  bool last;
  bool sent;
  unsigned long since;
};
// Declare this after Latch so Arduino IDE does not generate an earlier prototype.
bool fires(Latch &latch, bool condition, unsigned long now);

Latch gapLatch = {false, false, 0};
Latch obstacleLatch = {false, false, 0};

bool fires(Latch &latch, bool condition, unsigned long now) {
  if (condition != latch.last) {
    latch.last = condition;
    latch.since = now;
  }
  if (now - latch.since < STABLE_MS) return false;
  if (condition && !latch.sent) {
    latch.sent = true;
    return true;
  }
  if (!condition) latch.sent = false;
  return false;
}

void setMotor(int a, int b, int direction) {
  digitalWrite(a, direction < 0 ? HIGH : LOW);
  digitalWrite(b, direction > 0 ? HIGH : LOW);
}

void drive(int left, int right) {
  wantLeft = left;
  wantRight = right;
}

void stopMotors() {
  drive(0, 0);
}

void updateMotors() {
  unsigned long phase = millis() % PERIOD_MS;
  unsigned long leftOn = onMs * LEFT_PERCENT / 100;
  unsigned long rightOn = onMs * RIGHT_PERCENT / 100;
  setMotor(IN1, IN2, phase < leftOn ? wantLeft * LEFT_DIR : 0);
  setMotor(IN3, IN4, phase < rightOn ? wantRight * RIGHT_DIR : 0);
}

void handleBluetooth() {
  while (bt.available()) {
    char c = bt.read();
    if (c >= 'a' && c <= 'z') c -= 'a' - 'A';

    if (c == 'A' || c == 'M') {
      autoMode = c == 'A';
      cmd = 'S';
    } else if (c >= '1' && c <= '9') {
      onMs = map(c - '0', 1, 9, 12, 60);
    } else if (c == 'F' || c == 'B' || c == 'L' || c == 'R' || c == 'S') {
      cmd = c;
      autoMode = false;
    }
  }
}

// Returns distance in cm, or -1 if no echo (nothing in range).
float readDistanceCm() {
  digitalWrite(TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG, LOW);

  unsigned long echoUs = pulseIn(ECHO, HIGH, 12000UL);
  if (echoUs == 0) return -1;
  return echoUs * 0.0343f / 2.0f;
}

unsigned long lastSend = 0;
unsigned long lastUs = 0;
float dist = -1;

void setup() {
  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  pinMode(IN3, OUTPUT);
  pinMode(IN4, OUTPUT);

  pinMode(IR_LEFT, INPUT);
  pinMode(IR_RIGHT, INPUT);
  pinMode(TRIG, OUTPUT);
  pinMode(ECHO, INPUT);

  pinMode(BUZZER, OUTPUT);
  pinMode(GREEN_LED, OUTPUT);
  pinMode(RED_LED, OUTPUT);

  stopMotors();
  updateMotors();
  bt.begin(9600);   // default HC-05 data baud rate
}

void loop() {
  handleBluetooth();
  unsigned long now = millis();
  if (now - lastUs >= 60) {
    lastUs = now;
    dist = readDistanceCm();
  }
  bool obstacle = dist > 0 && dist <= STOP_DISTANCE_CM;
  bool leftOnTrack = digitalRead(IR_LEFT) == LOW;
  bool rightOnTrack = digitalRead(IR_RIGHT) == LOW;
  bool onTrack = leftOnTrack && rightOnTrack;
  bool blocked = false;

  if (autoMode) {
    blocked = !onTrack || obstacle;
    if (blocked) stopMotors();
    else drive(1, 1);
  } else {
    switch (cmd) {
      case 'F':
        blocked = obstacle;
        if (blocked) stopMotors();
        else drive(1, 1);
        break;
      case 'B': drive(-1, -1); break;
      case 'L': drive(0, 1); break;
      case 'R': drive(1, 0); break;
      default: stopMotors(); break;
    }
  }

  updateMotors();
  bool moving = wantLeft != 0 || wantRight != 0;
  digitalWrite(GREEN_LED, moving ? HIGH : LOW);
  digitalWrite(RED_LED, moving ? LOW : HIGH);
  digitalWrite(BUZZER, blocked ? HIGH : LOW);

  // Report sensor state independently of motor mode.
  if (onTrack) trackSeen = true;
  bool armed = trackSeen || now >= ARM_FALLBACK_MS;   // do not report a gap just because the car was powered off the rail
  if (fires(gapLatch, armed && !onTrack, now)) emit("IR_GAP");
  if (fires(obstacleLatch, obstacle, now)) emit("IR_OBSTRUCTION");
  if (now - lastHeartbeat >= HEARTBEAT_MS) {
    lastHeartbeat = now;
    emit("HB");
  }

  // Send readings to HC-05 every 300 ms (your original status line)
#if LEGACY_STATUS
  if (now - lastSend >= 300) {
    lastSend = now;
    bt.print(autoMode ? "AUTO" : "MANUAL");
    bt.print(" | LED:");
    bt.print(moving ? "GREEN" : "RED");
    bt.print(" | US:");
    if (dist < 0) bt.print("none");
    else { bt.print(dist, 1); bt.print("cm"); }
    bt.print(" | IR_L:");
    bt.print(leftOnTrack ? "detected" : "none");
    bt.print(" | IR_R:");
    bt.print(rightOnTrack ? "detected" : "none");
    bt.print(" | ON_MS:");
    bt.println(onMs);
  }
#endif

}
