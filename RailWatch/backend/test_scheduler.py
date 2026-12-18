from datetime import datetime
from backend.scheduler import plan, IST

NOW = int(datetime(2026, 11, 21, 2, tzinfo=IST).timestamp())

def job(id, priority="Critical", segment="North Line"):
    return dict(id=id, priority=priority, segment=segment, created=NOW, status="ESCALATED")

def test_simultaneous():
    first, second = plan([job("a"), job("b")], NOW)[0].values()
    assert first["end"] <= second["start"]

def test_night():
    slot = plan([job("a")], NOW)[0]["a"]
    assert slot["start"] == NOW+900
    assert plan([job("a")], NOW, shifts={"On-call": (0,1440)})[0]["a"]["crew"] == "On-call"

def test_displacement():
    crews = {"Night": (0,1440)}
    high = job("a", "High", "East Spur")
    first = plan([high], NOW, shifts=crews)[0]["a"]
    changed = plan([dict(high, **first), job("b")], NOW-60, shifts=crews)[0]
    assert changed["b"]["start"] == NOW+900
    assert changed["a"]["start"] >= changed["b"]["end"]

def test_no_crew():
    decisions, trains, blocks = plan([job("a")], NOW, shifts={})
    assert decisions["a"] is None
    assert "North Line" in blocks
    assert any(train["held"] for train in trains)

def test_train_buffer_and_shift_only():
    timetable = {"North Line": [(135, 160)]}
    crews = {"Shift": (0, 1440), "On-call": (0, 1440)}
    slot = plan([job("uv", "High")], NOW, timetable=timetable, shifts=crews)[0]["uv"]
    assert slot["start"] == NOW + 50*60
    assert slot["crew"] == "Shift"
    assert plan([job("uv", "High")], NOW, timetable=timetable,
                shifts={"On-call": (0, 1440)})[0]["uv"] is None
