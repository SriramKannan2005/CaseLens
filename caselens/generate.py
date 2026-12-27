"""Write a SIMULATED case folder and the answer key that goes with it.

The answer key records the facts planted here. It is never computed by the
contradiction typer, so the evaluation can compare the two independently.
"""

import argparse
import csv
import io
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

from caselens.videowriter import avi_bytes

DAY = datetime(2027, 1, 4)  # all true times below are Asia/Kolkata wall time
IST = timedelta(hours=5, minutes=30)
JITTER = 5  # seconds of random error on every logged reading

GATE, CCTV, PHONE, STATEMENTS = (
    "gate_access.csv", "cctv_log.csv", "phone_log.csv", "statements.txt")

SOURCES = [
    {"file": GATE, "kind": "csv", "timezone": "Asia/Kolkata", "module": "access_log"},
    {"file": CCTV, "kind": "csv", "timezone": "Asia/Kolkata", "module": "cctv_log"},
    {"file": PHONE, "kind": "csv", "timezone": "UTC", "module": "phone_log"},
    {"file": STATEMENTS, "kind": "text", "timezone": "Asia/Kolkata", "module": "statement"},
]

# Minimum walking time in seconds. "Annex" is deliberately missing.
TRAVEL = {
    ("Main Gate", "Library"): 420,
    ("Main Gate", "Lab Block"): 600,
    ("Main Gate", "Hostel"): 660,
    ("Main Gate", "Canteen"): 480,
    ("Library", "Lab Block"): 300,
    ("Library", "Hostel"): 540,
    ("Library", "Canteen"): 240,
    ("Lab Block", "Hostel"): 720,
    ("Lab Block", "Canteen"): 360,
    ("Hostel", "Canteen"): 390,
}


def travel_seconds(a, b):
    return TRAVEL.get((a, b)) or TRAVEL[(b, a)]


class _Case:
    def __init__(self, rng, offsets, jitter):
        self.jitter = jitter
        self.rng = rng
        self.offsets = offsets
        self.rows = {GATE: [], CCTV: [], PHONE: []}
        self.statements = []

    def log(self, file, true_time, subject, location, description, ref=""):
        """Record what this source's clock showed for an event at true_time."""
        error = self.offsets[file] + self.rng.randint(-self.jitter, self.jitter)
        shown = true_time + timedelta(seconds=error)
        if file == PHONE:
            shown -= IST
        row = [shown.strftime("%Y-%m-%d %H:%M:%S"), subject, location, description, ref]
        self.rows[file].append(row)
        return (file, row)

    def statement(self, kind, subject, location, description, start=None, end=None):
        when = f"{start:%Y-%m-%d %H:%M} - {end:%H:%M}" if start else "unknown"
        text = f"{when} | {kind} | {subject} | {location} | {description}"
        self.statements.append(text)
        return (STATEMENTS, text)


def _plant(case):
    """Plant one scenario per label and return them with unresolved line numbers."""
    rng = case.rng

    def at(hour):
        return DAY.replace(hour=hour) + timedelta(seconds=rng.randint(0, 600))

    def after(time, seconds):
        return time + timedelta(seconds=seconds)

    def seen(file, time, subject, location):
        text = {GATE: "Badge read", CCTV: "Camera sighting", PHONE: "Phone location fix"}
        return case.log(file, time, subject, location, text[file])

    t = at(9)
    need = travel_seconds("Main Gate", "Lab Block")
    hard = [seen(GATE, t, "P1", "Main Gate"),
            seen(CCTV, after(t, rng.randint(60, need - 300)), "P1", "Lab Block")]

    t = at(10)
    need = travel_seconds("Library", "Hostel")
    soft = [seen(CCTV, t, "P2", "Library"),
            seen(PHONE, after(t, need + rng.randint(-2, 2)), "P2", "Hostel")]

    start = DAY.replace(hour=11, minute=rng.randint(0, 10))
    end = after(start, 300)
    need = travel_seconds("Canteen", "Main Gate")
    consistent = [
        case.statement("throughout", "P3", "Canteen", "I was having tea in the canteen", start, end),
        seen(GATE, after(end, need + rng.randint(300, 600)), "P3", "Main Gate"),
    ]

    t = at(12)
    need = travel_seconds("Canteen", "Lab Block")
    raw_misleading = [
        seen(PHONE, t, "P4", "Canteen"),
        seen(CCTV, after(t, need + rng.randint(300, 400)), "P4", "Lab Block"),
    ]

    t = at(13)
    gap_travel = [seen(GATE, t, "P5", "Main Gate"),
                  seen(CCTV, after(t, 600), "P5", "Annex")]

    gap_time = [case.statement("within", "P6", "Library",
                               "I went to the library, I do not know when"),
                seen(GATE, at(14), "P6", "Main Gate")]

    def overlapping(kind, hour, subject, first_place, second_place):
        start = DAY.replace(hour=hour, minute=rng.randint(0, 5))
        return [case.statement(kind, subject, place, f"I was in the {place.lower()}",
                               after(start, shift), after(start, shift + 1200))
                for shift, place in ((0, first_place), (600, second_place))]

    overlap_throughout = overlapping("throughout", 15, "P7", "Library", "Hostel")
    overlap_within = overlapping("within", 16, "P8", "Canteen", "Lab Block")

    gap_place = [
        seen(GATE, at(17), "P9", "Main Gate"),
        case.statement("within", "P9", "unknown", "I was somewhere else",
                       DAY.replace(hour=17), DAY.replace(hour=17, minute=30))]

    return [("hard", "P1", "HARD", hard),
            ("soft", "P2", "SOFT", soft),
            ("consistent", "P3", "NONE", consistent),
            ("raw_misleading", "P4", "NONE", raw_misleading),
            ("gap_travel", "P5", "GAP", gap_travel),
            ("gap_time", "P6", "GAP", gap_time),
            ("overlap_throughout", "P7", "HARD", overlap_throughout),
            ("overlap_within", "P8", "SOFT", overlap_within),
            ("gap_place", "P9", "GAP", gap_place)]


def _plant_shared_events(case):
    """Events seen by both the reference clock and another source, for offset estimation."""
    number = 0
    for file, description in ((CCTV, "Camera sighting"), (PHONE, "Phone location fix")):
        for i in range(4):
            number += 1
            ref = f"SYNC-{number}"
            t = DAY.replace(hour=8) + timedelta(
                minutes=5 * number, seconds=case.rng.randint(0, 120))
            case.log(GATE, t, f"V{number}", "Main Gate", "Badge read", ref)
            case.log(file, t, f"V{number}", "Main Gate", description, ref)


VIDEO = "camera.avi"
WIDTH, HEIGHT, FPS = 160, 48, 25
MARKS = (20, 140)  # pixel columns of the two road marks
FONT = {"S": "01111 10000 10000 01110 00001 00001 11110",
        "I": "11111 00100 00100 00100 00100 00100 11111",
        "M": "10001 11011 10101 10101 10001 10001 10001",
        "U": "10001 10001 10001 10001 10001 10001 01110",
        "L": "10000 10000 10000 10000 10000 10000 11111",
        "A": "01110 10001 10001 11111 10001 10001 10001",
        "T": "11111 00100 00100 00100 00100 00100 00100",
        "E": "11111 10000 10000 11110 10000 10000 11111",
        "D": "11110 10001 10001 10001 10001 10001 11110"}


def _rectangle(image, left, top, right, bottom, colour):
    left, right = max(left, 0), min(right, WIDTH)
    for y in range(top, bottom):
        if right > left:
            image[(y * WIDTH + left) * 3:(y * WIDTH + right) * 3] = colour * (right - left)


def _background():
    image = bytearray(bytes((60, 60, 60)) * (WIDTH * HEIGHT))
    for mark in MARKS:
        _rectangle(image, mark, 14, mark + 1, HEIGHT, bytes((255, 255, 255)))
    for i, letter in enumerate("SIMULATED"):
        for y, bits in enumerate(FONT[letter].split()):
            for x, bit in enumerate(bits):
                if bit == "1":
                    _rectangle(image, 4 + i * 6 + x, 3 + y, 5 + i * 6 + x, 4 + y,
                               bytes((255, 255, 255)))
    return image


def _vehicle_video(rng):
    """A block passing two marks at a steady speed. Return (video bytes, settings, truth)."""
    true_kmh = rng.uniform(30, 60)
    true_distance = 20.0 + rng.uniform(-0.4, 0.4)
    pixels_per_frame = true_kmh / 3.6 * (MARKS[1] - MARKS[0]) / true_distance / FPS
    start = 8 + rng.random() * pixels_per_frame

    background, frames, reached = _background(), [], [None, None]
    front = 0
    while front < MARKS[1] + 10:
        front = int(start + pixels_per_frame * len(frames))  # column of the front edge
        for i, mark in enumerate(MARKS):
            if reached[i] is None and front >= mark:
                reached[i] = len(frames)
        image = bytearray(background)
        _rectangle(image, front - 9, 30, front + 1, 40, bytes((0, 255, 255)))  # yellow
        frames.append(bytes(image))

    kind = rng.choice(["SUPPORTED", "CONTRADICTED", "UNDETERMINED"])
    low, high = {"SUPPORTED": (0.7, 1.3), "CONTRADICTED": (1.3, 1.6),
                 "UNDETERMINED": (1.0, 1.5)}[kind]  # claim as a multiple of the truth
    settings = {"video": VIDEO, "distance_m": 20.0, "distance_error_m": 0.5,
                "claim_kmh_low": round(true_kmh * low, 1),
                "claim_kmh_high": round(true_kmh * high, 1)}
    truth = {"true_kmh": true_kmh, "true_distance_m": true_distance,
             "start_frame": reached[0], "end_frame": reached[1], "expected": kind}
    return avi_bytes(frames, WIDTH, HEIGHT, FPS), settings, truth


def _csv_text(header, rows):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def _write(path, text):
    path.write_bytes(text.encode("utf-8"))  # same bytes on every platform


def _new_case(out_dir, seed, jitter):
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} already has files; choose an empty folder")
    out_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    offsets = {GATE: 0, CCTV: -rng.randint(360, 480), PHONE: rng.randint(150, 260),
               STATEMENTS: 0}
    case = _Case(rng, offsets, jitter)
    _plant_shared_events(case)
    return case


def _write_sources(out_dir, case):
    """Write the logs, statements and travel table. Return each item's line number."""
    lines = {}
    for file, rows in case.rows.items():
        rows.sort()
        for number, row in enumerate(rows, start=2):  # line 1 is the header
            lines[(file, id(row))] = number
        _write(out_dir / file,
               _csv_text(["time", "subject", "location", "description", "ref"], rows))

    header = ["# SIMULATED DATA. Witness statements.",
              "# start - end | throughout or within | subject | location | statement"]
    for number, text in enumerate(case.statements, start=len(header) + 1):
        lines[(STATEMENTS, id(text))] = number
    _write(out_dir / STATEMENTS, "\n".join(header + case.statements) + "\n")

    _write(out_dir / "travel_times.csv", _csv_text(
        ["from", "to", "min_seconds"], [[a, b, s] for (a, b), s in TRAVEL.items()]))
    return lines


def _events(events, lines):
    return [{"file": file, "line": lines[(file, id(item))]} for file, item in events]


def generate_case(out_dir, seed, jitter=JITTER):
    out_dir = Path(out_dir)
    case = _new_case(out_dir, seed, jitter)
    scenarios = _plant(case)
    lines = _write_sources(out_dir, case)

    video, speed_settings, speed_truth = _vehicle_video(case.rng)
    (out_dir / VIDEO).write_bytes(video)

    _write(out_dir / "case.json", json.dumps({
        "simulated": True,
        "name": f"SIMULATED case (seed {seed})",
        "timezone": "Asia/Kolkata",  # how times are shown
        "reference_source": GATE,
        "travel_table": "travel_times.csv",
        "sources": SOURCES,
        "speed_check": speed_settings,
    }, indent=2) + "\n")

    _write(out_dir / "answer_key.json", json.dumps({
        "simulated": True,
        "seed": seed,
        "reference_source": GATE,
        "clock_offsets_seconds": case.offsets,
        "jitter_seconds": jitter,
        "speed": speed_truth,
        "scenarios": [
            {"id": name, "subject": subject, "expected": expected,
             "events": _events(events, lines)}
            for name, subject, expected, events in scenarios
        ],
    }, indent=2) + "\n")


BOUNDARY_GAPS = range(-60, 61, 5)  # true gap minus travel time, in seconds


def generate_boundary_case(out_dir, seed, jitter=JITTER):
    """A separate set for the evaluation: true gaps close to the travel time.

    The key holds only the true gap and the travel time. It holds no label, so
    neither correction method is scored by its own idea of the answer.
    """
    out_dir = Path(out_dir)
    case = _new_case(out_dir, seed, jitter)
    rng = case.rng
    pairs = []
    for first, second in ((GATE, CCTV), (GATE, PHONE), (CCTV, PHONE)):
        for difference in BOUNDARY_GAPS:
            subject = f"N{len(pairs) + 1}"
            a, b = rng.choice(list(TRAVEL))
            travel = travel_seconds(a, b)
            t = DAY.replace(hour=rng.randint(9, 20)) + timedelta(seconds=rng.randint(0, 3599))
            gap = travel + difference
            events = [case.log(first, t, subject, a, "Simulated record"),
                      case.log(second, t + timedelta(seconds=gap), subject, b,
                               "Simulated record")]
            pairs.append((subject, gap, travel, events))
    lines = _write_sources(out_dir, case)

    _write(out_dir / "case.json", json.dumps({
        "simulated": True,
        "name": f"SIMULATED near-boundary case (seed {seed})",
        "timezone": "Asia/Kolkata",
        "reference_source": GATE,
        "travel_table": "travel_times.csv",
        "sources": SOURCES,
    }, indent=2) + "\n")
    _write(out_dir / "answer_key.json", json.dumps({
        "simulated": True,
        "seed": seed,
        "clock_offsets_seconds": case.offsets,
        "jitter_seconds": jitter,
        "pairs": [{"subject": subject, "true_gap_seconds": gap, "travel_seconds": travel,
                   "events": _events(events, lines)}
                  for subject, gap, travel, events in pairs],
    }, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description="Generate a SIMULATED case folder.")
    parser.add_argument("--out", default="data/sample_case")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    generate_case(args.out, args.seed)
    print(f"SIMULATED case written to {args.out} (seed {args.seed})")


if __name__ == "__main__":
    main()
