"""Runs RailWatch-Car.ino on a PC against scripted sensor behaviour and checks the frames the way
the phone app does (backend/android Protocol.kt). Needs g++. Run from the project root: python -m pytest firmware/test"""
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).parent
SKETCH = HERE.parent / "RailWatch-Car" / "RailWatch-Car.ino"
SENSORS = {"IR_GAP", "IR_OBSTRUCTION", "UV_OBJECT"}

def crc(text):  # identical to Protocol.crc in the Android app
    value = 0
    for byte in text.encode("ascii"):
        value ^= byte
        for _ in range(8):
            value = ((value << 1) ^ (7 if value & 128 else 0)) & 255
    return value

def parse(line):  # identical rules to Protocol.parse in the Android app
    fields = line.split(",")
    if len(fields) != 3 or (fields[0] not in SENSORS and fields[0] != "HB"):
        return None
    try:
        sequence = int(fields[1])
        if len(fields[2]) != 2 or int(fields[2], 16) != crc(f"{fields[0]},{fields[1]}"):
            return None
    except ValueError:
        return None
    return fields[0], sequence

@pytest.fixture(scope="module")
def sim(tmp_path_factory):
    if not shutil.which("g++"):
        pytest.skip("g++ not available")
    out = tmp_path_factory.mktemp("sim") / "sim"
    subprocess.run(["g++", "-std=c++17", "-Wall", f"-I{HERE/'stubs'}", f'-DSKETCH="{SKETCH}"', "-include", "Arduino.h",
                    str(HERE / "harness.cpp"), "-o", str(out)], check=True)
    return out

def run(sim, tmp_path, steps, end):
    scenario = tmp_path / "scenario.txt"
    scenario.write_text("\n".join(steps) + "\n")
    text = subprocess.run([str(sim), str(scenario), str(end)], capture_output=True, text=True, check=True).stdout
    frames, ignored = [], 0
    for row in text.splitlines():
        time, _, line = row.partition("\t")
        frame = parse(line)
        if frame:
            frames.append((int(time), *frame))
        else:
            ignored += 1
    return frames, ignored

def events(frames):
    return [(t, kind) for t, kind, _ in frames if kind != "HB"]

def test_quiet_track_sends_only_heartbeats(sim, tmp_path):
    frames, ignored = run(sim, tmp_path, ["0 1 1 -1"], 12000)
    assert events(frames) == []
    beats = [t for t, k, _ in frames if k == "HB"]
    assert len(beats) == 2 and abs(beats[0] - 5000) <= 150 and abs(beats[1] - 10000) <= 250
    assert ignored > 20   # the 300 ms text status lines are not valid frames, so the phone ignores them

def test_gap_sends_one_event_per_episode_even_if_held(sim, tmp_path):
    steps = ["0 1 1 -1", "1000 1 0 -1", "3000 1 1 -1", "4000 0 1 -1", "4500 1 1 -1"]
    got = events(run(sim, tmp_path, steps, 6000)[0])
    assert [k for _, k in got] == ["IR_GAP", "IR_GAP"]
    assert 1000 < got[0][0] <= 1300 and 4000 < got[1][0] <= 4300

def test_short_glitch_is_ignored(sim, tmp_path):
    assert events(run(sim, tmp_path, ["0 1 1 -1", "1000 0 1 -1", "1050 1 1 -1"], 3000)[0]) == []

def test_obstacle_within_20cm_sends_one_event(sim, tmp_path):
    steps = ["0 1 1 -1", "1000 1 1 15", "3000 1 1 -1", "4000 1 1 25"]
    got = events(run(sim, tmp_path, steps, 6000)[0])
    assert [k for _, k in got] == ["IR_OBSTRUCTION"]

def test_booting_off_the_rail_does_not_report_a_gap_until_the_fallback(sim, tmp_path):
    got = events(run(sim, tmp_path, ["0 0 0 -1"], 40000)[0])
    assert [k for _, k in got] == ["IR_GAP"] and got[0][0] >= 30000

def test_sequence_numbers_increase_and_frames_pass_the_app_parser(sim, tmp_path):
    steps = ["0 1 1 -1", "1000 1 0 -1", "2000 1 1 15", "3000 1 1 -1"]
    frames = run(sim, tmp_path, steps, 12000)[0]
    numbers = [n for _, _, n in frames]
    assert numbers == sorted(numbers) and len(set(numbers)) == len(numbers) and len(frames) >= 4

def test_a_corrupted_frame_is_rejected_by_the_parser():
    good = "IR_GAP,7," + format(crc("IR_GAP,7"), "02X")
    assert parse(good) == ("IR_GAP", 7)
    assert parse(good[:-1] + ("0" if good[-1] != "0" else "1")) is None


def test_manual_command_and_speed_keep_reporting_hazards(sim, tmp_path):
    scenario = tmp_path / "manual.txt"
    scenario.write_text("0 1 1 15\n")
    result = subprocess.run([str(sim), str(scenario), "6000", "9F"],
                            capture_output=True, text=True, check=True)
    lines = [row.split("\t", 1)[1] for row in result.stdout.splitlines()]
    assert any("MANUAL | LED:RED" in line and "ON_MS:60" in line for line in lines)
    frames = [parse(line) for line in lines]
    assert [frame[0] for frame in frames if frame] == ["IR_OBSTRUCTION", "HB"]
