-#include <SoftwareSerial.h>

// ---- L298N motor inputs ----
const int IN1 = 2;
const int IN2 = 8;
const int IN3 = A0;
const int IN4 = A1;

// ---- Sensors ----
const int IR_LEFT = 4;
const int IR_RIGHT = 12;
const int TRIG = 6;
const int ECHO = 7;

const int TRACK_LEVEL = LOW;

// ---- Bluetooth ----
SoftwareSerial bt(10, 11);

const float STOP_DISTANCE_CM = 20.0;
const bool MANUAL_FORWARD_STOPS_AT_GAP = true;

// ---- Motor tuning: REVERSED DIRECTIONS ----
const int LEFT_DIR = -1;
const int RIGHT_DIR = 1;

const int PERIOD_MS = 100;
const int LEFT_PERCENT = 40;
const int RIGHT_PERCENT = 100;

int onMs = 14;

bool autoMode = true;
char cmd = 'S';

int wantLeft = 0;
int wantRight = 0;

// ---- RailWatch event protocol ----
#define LEGACY_STATUS 1
#define TEST_COMMANDS 1

const unsigned long STABLE_MS = 100;
const unsigned long HEARTBEAT_MS = 5000;
const unsigned long ARM_FALLBACK_MS = 30000;

uint32_t sequence = 0;
unsigned long lastHeartbeat = 0;

bool trackSeen = false;

// ---- Checksum ----
uint8_t checksum(const char *text) {
  uint8_t value = 0;

  while (*text) {
    value ^= (uint8_t)*text++;

    for (int i = 0; i < 8; ++i) {
      value = (value << 1) ^
              ((value & 0x80) ? 0x07 : 0);
    }
  }

  return value;
}

// ---- Send event to phone ----
void emit(const char *type) {
  char payload[36], frame[44];

  snprintf(payload, sizeof(payload), "%s,%lu",
           type, (unsigned long)++sequence);

  snprintf(frame, sizeof(frame), "%s,%02X",
           payload, checksum(payload));

  bt.println(frame);
}

// ---- Event detection ----
bool gapLast = false;
bool gapSent = false;

bool obstacleLast = false;
bool obstacleSent = false;

unsigned long gapSince = 0;
unsigned long obstacleSince = 0;

bool fires(bool &last, bool &sent,
           unsigned long &since,
           bool condition, unsigned long now) {

  if (condition != last) {
    last = condition;
    since = now;
  }

  if (now - since < STABLE_MS)
    return false;

  if (condition && !sent) {
    sent = true;
    return true;
  }

  if (!condition)
    sent = false;

  return false;
}

// ---- Motor control ----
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

  unsigned long leftOn =
      onMs * LEFT_PERCENT / 100;

  unsigned long rightOn =
      onMs * RIGHT_PERCENT / 100;

  setMotor(
    IN1, IN2,
    phase < leftOn ? wantLeft * LEFT_DIR : 0
  );

  setMotor(
    IN3, IN4,
    phase < rightOn ? wantRight * RIGHT_DIR : 0
  );
}

// ---- Bluetooth commands ----
// A = Automatic mode
// M = Manual mode
// F = Forward
// B = Backward
// L = Left
// R = Right
// S = Stop
// 1-9 = Speed
// G = Test gap alert
// O = Test obstruction alert

void handleBluetooth() {

  while (bt.available()) {

    char c = bt.read();

    if (c >= 'a' && c <= 'z')
      c -= 'a' - 'A';

#if TEST_COMMANDS

    if (c == 'G') {
      emit("IR_GAP");
      continue;
    }

    if (c == 'O') {
      emit("IR_OBSTRUCTION");
      continue;
    }

#endif

    if (c == 'A' || c == 'M') {

      autoMode = (c == 'A');
      cmd = 'S';

    } else if (c >= '1' && c <= '9') {

      onMs = map(c - '0', 1, 9, 8, 30);

    } else if (
      c == 'F' || c == 'B' ||
      c == 'L' || c == 'R' || c == 'S'
    ) {

      cmd = c;
      autoMode = false;
    }
  }
}

// ---- Ultrasonic sensor ----
float readDistanceCm() {

  digitalWrite(TRIG, LOW);
  delayMicroseconds(2);

  digitalWrite(TRIG, HIGH);
  delayMicroseconds(10);

  digitalWrite(TRIG, LOW);

  unsigned long echoUs =
      pulseIn(ECHO, HIGH, 12000UL);

  if (echoUs == 0)
    return -1;

  return echoUs * 0.0343f / 2.0f;
}

unsigned long lastSend = 0;
unsigned long lastUs = 0;

float dist = -1;

// ---- Setup ----
void setup() {

  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  pinMode(IN3, OUTPUT);
  pinMode(IN4, OUTPUT);

  pinMode(IR_LEFT, INPUT);
  pinMode(IR_RIGHT, INPUT);

  pinMode(TRIG, OUTPUT);
  pinMode(ECHO, INPUT);

  stopMotors();
  updateMotors();

  bt.begin(9600);
}

// ---- Main loop ----
void loop() {

  handleBluetooth();

  unsigned long now = millis();

  // Read ultrasonic sensor every 60 ms
  if (now - lastUs >= 60) {
    lastUs = now;
    dist = readDistanceCm();
  }

  bool obstacle =
      dist > 0 && dist <= STOP_DISTANCE_CM;

  bool leftOnTrack =
      digitalRead(IR_LEFT) == TRACK_LEVEL;

  bool rightOnTrack =
      digitalRead(IR_RIGHT) == TRACK_LEVEL;

  bool onTrack = leftOnTrack && rightOnTrack;

  bool blocked = false;

  // ---- Automatic mode ----
  if (autoMode) {

    blocked = !onTrack || obstacle;

    if (blocked)
      stopMotors();
    else
      drive(1, 1);

  }

  // ---- Manual mode ----
  else {

    switch (cmd) {

      case 'F':

        blocked = obstacle ||
          (MANUAL_FORWARD_STOPS_AT_GAP && !onTrack);

        if (blocked)
          stopMotors();
        else
          drive(1, 1);

        break;

      case 'B':
        drive(-1, -1);
        break;

      case 'L':
        drive(0, 1);
        break;

      case 'R':
        drive(1, 0);
        break;

      default:
        stopMotors();
        break;
    }
  }

  updateMotors();

  bool moving = wantLeft != 0 || wantRight != 0;

  // ---- Track gap detection ----
  if (onTrack)
    trackSeen = true;

  bool armed =
      trackSeen || now >= ARM_FALLBACK_MS;

  if (fires(
        gapLast,
        gapSent,
        gapSince,
        armed && !onTrack,
        now
      )) {

    emit("IR_GAP");
  }

  // ---- Obstruction detection ----
  if (fires(
        obstacleLast,
        obstacleSent,
        obstacleSince,
        obstacle,
        now
      )) {

    emit("IR_OBSTRUCTION");
  }

  // ---- Heartbeat every 5 seconds ----
  if (now - lastHeartbeat >= HEARTBEAT_MS) {

    lastHeartbeat = now;
    emit("HB");
  }

  // ---- Send sensor status to mobile app ----
#if LEGACY_STATUS

  if (now - lastSend >= 300) {

    lastSend = now;

    bt.print(autoMode ? "AUTO" : "MANUAL");

    bt.print(" | LED:");
    bt.print(moving ? "GREEN" : "RED");

    bt.print(" | US:");

    if (dist < 0) {
      bt.print("none");
    } else {
      bt.print(dist, 1);
      bt.print("cm");
    }

    bt.print(" | IR_L:");
    bt.print(leftOnTrack ? "detected" : "none");

    bt.print(" | IR_R:");
    bt.print(rightOnTrack ? "detected" : "none");

    bt.print(" | ON_MS:");
    bt.println(onMs);
  }

#endif
}
