from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
MINUTE = 60
TRAINS = {"North Line": [(480, 500), (600, 625), (900, 920), (1260, 1280)],
          "East Spur": [(510, 540), (700, 720), (1140, 1170)],
          "West Loop": [(540, 560), (810, 850), (1380, 1400)]}
CREWS = {"Day": (360, 840), "Evening": (840, 1320),
         "Night": (1320, 1800), "On-call": (0, 1440)}
PRIORITY = {"Critical": 0, "High": 1, "Medium": 2}
ACTIVE = {"SCHEDULED", "ESCALATED"}

def overlaps(start, end, other_start, other_end):
    return start < other_end and other_start < end

def plan(rows, now, timetable=TRAINS, shifts=CREWS):
    midnight = datetime.fromtimestamp(now, IST).replace(hour=0, minute=0, second=0, microsecond=0)
    trains, crews = [], []
    horizon = now + 86400
    for day in (-1, 0, 1, 2):
        date = midnight + timedelta(days=day)
        base = int(date.timestamp())
        for segment, slots in timetable.items():
            for index, (start, end) in enumerate(slots, 1):
                trains.append(dict(id=f"{segment}-{date:%Y%m%d}-{index}", segment=segment,
                                   start=base + start*60, end=base + end*60))
        for crew, (start, end) in shifts.items():
            if crew != "On-call" or (start, end) != (0, 1440):
                crews.append((crew, base + start*60, base + end*60))
    if shifts.get("On-call") == (0, 1440):
        crews.append(("On-call", now, horizon))
    reserved, decisions = [], {}
    active = sorted((r for r in rows if r["status"] in ACTIVE),
                    key=lambda r: (PRIORITY[r["priority"]], r["created"], r["id"]))
    # Preserve repairs already in progress.
    for row in active:
        if row.get("start") is not None and row["start"] <= now:
            slot = {key: row[key] for key in ("start", "end", "crew")}
            decisions[row["id"]] = slot
            if row["end"] > now:
                reserved.append(dict(slot, segment=row["segment"]))
    blocks = {}
    for row in active:
        if row["priority"] == "Critical":
            blocks[row["segment"]] = min(blocks.get(row["segment"], now), row["created"], now)
    for row in active:
        if row["id"] in decisions:
            continue
        segment = row["segment"]
        critical = row["priority"] == "Critical"
        decisions[row["id"]] = None
        if segment not in timetable or (not critical and segment in blocks):
            continue
        earliest = max(now, row["created"] + (900 if critical else 0))
        begin = int(earliest if critical else (earliest + 59) // 60 * 60)
        duration = {"Critical": 60, "High": 45, "Medium": 30}[row["priority"]] * 60
        relevant = [t for t in trains if t["segment"] == segment]
        for start in range(begin, int(horizon - duration) + 1, MINUTE):
            end = start + duration
            if not critical and any(overlaps(start, end, t["start"]-600, t["end"]+600) for t in relevant):
                continue
            conflicts = [r for r in reserved if overlaps(start, end, r["start"], r["end"])]
            if any(r["segment"] == segment for r in conflicts):
                continue
            crew = next((name for name, a, b in crews if a <= start and end <= b
                         and (critical or name != "On-call")
                         and all(r["crew"] != name for r in conflicts)), None)
            if crew:
                decisions[row["id"]] = dict(start=start, end=end, crew=crew)
                reserved.append(dict(decisions[row["id"]], segment=segment))
                break
    # Blocks last until the last critical on the segment is closed by an inspector.
    trains = [dict(t, held=t["segment"] in blocks and t["end"] > blocks[t["segment"]])
              for t in trains if t["end"] > now and t["start"] < horizon]
    return decisions, trains, sorted(blocks)
