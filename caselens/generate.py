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
    def __init__(self, rng, offsets):
        self.rng = rng
        self.offsets = offsets
        self.rows = {GATE: [], CCTV: [], PHONE: []}
        self.statements = []

    def log(self, file, true_time, subject, location, description, ref=""):
        """Record what this source's clock showed for an event at true_time."""
        error = self.offsets[file] + self.rng.randint(-JITTER, JITTER)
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


def _csv_text(header, rows):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def _write(path, text):
    path.write_bytes(text.encode("utf-8"))  # same bytes on every platform


def generate_case(out_dir, seed):
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} already has files; choose an empty folder")
    out_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    offsets = {GATE: 0, CCTV: -rng.randint(360, 480), PHONE: rng.randint(150, 260),
               STATEMENTS: 0}
    case = _Case(rng, offsets)
    _plant_shared_events(case)
    scenarios = _plant(case)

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

    _write(out_dir / "case.json", json.dumps({
        "simulated": True,
        "name": f"SIMULATED case (seed {seed})",
        "reference_source": GATE,
        "travel_table": "travel_times.csv",
        "sources": SOURCES,
    }, indent=2) + "\n")

    _write(out_dir / "answer_key.json", json.dumps({
        "simulated": True,
        "seed": seed,
        "reference_source": GATE,
        "clock_offsets_seconds": offsets,
        "jitter_seconds": JITTER,
        "scenarios": [
            {"id": name, "subject": subject, "expected": expected,
             "events": [{"file": file, "line": lines[(file, id(item))]}
                        for file, item in events]}
            for name, subject, expected, events in scenarios
        ],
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
