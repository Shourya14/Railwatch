#pragma once
#include <string>
extern std::string btOut;
extern std::string btIn;
extern unsigned long fakeNow;
struct SoftwareSerial {
  SoftwareSerial(int, int) {}
  void begin(long) {}
  int available() { return btIn.size(); }
  int read() { int c = btIn.front(); btIn.erase(0, 1); return c; }
  void println(int value) { btOut += std::to_string(value) + "\r\n"; }
  void print(const char *s) { btOut += s; }
  void print(float v, int digits) { char b[32]; snprintf(b, sizeof b, "%.*f", digits, v); btOut += b; }
  void println(const char *s) { btOut += s; btOut += "\r\n"; }
};
