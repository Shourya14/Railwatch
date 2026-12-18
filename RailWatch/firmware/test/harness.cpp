#include "Arduino.h"
#include "SoftwareSerial.h"
unsigned long fakeNow = 0;
std::function<int(int)> readPin;
std::function<unsigned long()> echoMicros;
int pinState[32];
std::string btOut;
std::string btIn;
#include SKETCH
#include <cstdlib>
#include <iostream>
// Scenario file lines: "<ms> <irLeftLow 0/1> <irRightLow 0/1> <distance_cm or -1>"; state holds until the next line.
int main(int argc, char **argv) {
  struct Step { unsigned long at; int left, right; double cm; };
  std::vector<Step> steps;
  unsigned long end = std::strtoul(argv[2], nullptr, 10);
  FILE *f = fopen(argv[1], "r");
  Step s;
  while (fscanf(f, "%lu %d %d %lf", &s.at, &s.left, &s.right, &s.cm) == 4) steps.push_back(s);
  auto current = [&]() { Step c = steps[0]; for (auto &x : steps) if (x.at <= fakeNow) c = x; return c; };
  readPin = [&](int pin) { Step c = current(); return pin == IR_LEFT ? (c.left ? LOW : HIGH) : pin == IR_RIGHT ? (c.right ? LOW : HIGH) : HIGH; };
  echoMicros = [&]() { Step c = current(); return c.cm < 0 ? 0UL : (unsigned long)(c.cm * 2.0 / 0.0343); };
  setup();
  if (argc > 3) btIn = argv[3];
  while (fakeNow < end) {
    unsigned long before = btOut.size();
    loop();
    ++fakeNow;
    // print each completed line with its time
    for (size_t i = before; i < btOut.size();) {
      size_t nl = btOut.find('\n', i);
      if (nl == std::string::npos) break;
      std::string line = btOut.substr(i, nl - i);
      while (!line.empty() && line.back() == '\r') line.pop_back();
      std::cout << fakeNow << "\t" << line << "\n";
      i = nl + 1;
    }
    if (btOut.size() > 100000) btOut.clear();
  }
}
