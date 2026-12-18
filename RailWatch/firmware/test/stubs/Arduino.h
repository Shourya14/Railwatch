// Minimal Arduino API stand-in so the sketch's logic can be run and tested on a PC.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <functional>
#include <vector>
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
const int A0 = 14, A1 = 15, A2 = 16, A3 = 17;
extern unsigned long fakeNow;
extern std::function<int(int)> readPin;          // scripted digitalRead
extern std::function<unsigned long()> echoMicros; // scripted ultrasonic echo
extern int pinState[32];
inline void pinMode(int, int) {}
inline void digitalWrite(int pin, int value) { pinState[pin] = value; }
inline int digitalRead(int pin) { return readPin(pin); }
inline void delayMicroseconds(unsigned) {}
inline unsigned long pulseIn(int, int, unsigned long) { return echoMicros(); }
inline unsigned long millis() { return fakeNow; }
inline void delay(unsigned long ms) { fakeNow += ms; }

inline long map(long value, long fromMin, long fromMax, long toMin, long toMax) {
  return (value - fromMin) * (toMax - toMin) / (fromMax - fromMin) + toMin;
}
