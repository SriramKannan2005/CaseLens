"""Read a case folder and check every file before anything is stored.

Nothing here touches the database. Files are read through the function given to
parse_case, and only case.json, the travel table and the listed sources are read.
Times are converted to UTC but not yet corrected for clock offsets.
"""

import csv
import io
import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

CASE_FILE = "case.json"
SIMULATED = "SIMULATED DATA"
OWN_EXPERIMENT = "OWN EXPERIMENT DATA"  # speed clips the project owner recorded
OWN_MARK = "own experiment"  # the value of data_origin in case.json
CSV_COLUMNS = ["time", "subject", "location", "description", "ref"]
TRAVEL_COLUMNS = ["from", "to", "min_seconds"]
MAP_COLUMNS = ["place", "x", "y"]
DISTANCE_COLUMNS = ["from", "to", "metres"]
VEHICLE = re.compile(r"VEHICLE-\d{1,3}")  # a made-up code, so never a number plate
# Two decimal numbers side by side, or degrees: a place must be a made-up name instead.
COORDINATES = re.compile(r"-?\d{1,3}\.\d{2,}\s*°?\s*[NSEW]?\s*[,;/ ]\s*-?\d{1,3}\.\d{2,}|\d\s*[°º]")
JOINERS = "\u200c\u200d"  # needed to write several Indic scripts


def _unsafe(char):
    """Control, line-break and hidden direction characters can disguise output."""
    return (unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp")
            and char not in JOINERS)


def safe(text):
    """Text for printing, with anything that could disguise it escaped."""
    return "".join(c.encode("unicode_escape").decode("ascii") if _unsafe(c) else c
                   for c in str(text))


def has_control_characters(*values):
    return any(_unsafe(c) for value in values for c in value)


@dataclass(frozen=True)
class Problem:
    file: str
    line: int | None
    message: str

    def __str__(self):
        where = self.file if self.line is None else f"{self.file} line {self.line}"
        return safe(f"{where}: {self.message}")


class CaseError(Exception):
    def __init__(self, problems):
        super().__init__("\n".join(str(p) for p in problems))
        self.problems = problems


@dataclass(frozen=True)
class Source:
    file: str
    kind: str  # "csv" (a device clock) or "text" (times stated by a person)
    timezone: str
    module: str


@dataclass(frozen=True)
class Record:
    source_file: str
    source_line: int
    module: str
    description: str
    subject: str
    location: str | None  # None: unknown place
    shown_start: datetime | None  # in UTC, as the source showed it
    shown_end: datetime | None
    ref: str = ""
    time_kind: str | None = None  # "within" or "throughout"


@dataclass(frozen=True)
class SpeedCheck:
    video: str
    distance_m: float
    distance_error_m: float
    claim_kmh_low: float
    claim_kmh_high: float


@dataclass(frozen=True)
class Vehicles:
    codes: tuple = ()
    places: dict = field(default_factory=dict)  # place -> (x, y) on a made-up map, 0 to 100
    distances: dict = field(default_factory=dict)  # frozenset of two places -> shortest road, metres


@dataclass(frozen=True)
class Case:
    name: str
    reference_source: str
    sources: list
    records: list
    travel: dict  # frozenset of two places -> minimum seconds
    files: list  # every file that was read
    speed_check: SpeedCheck | None = None
    display_timezone: str = "UTC"  # how times are shown; never used by a rule
    data_label: str = SIMULATED
    vehicles: Vehicles | None = None


def parse_case(read):
    """read(file name) returns bytes. Raise CaseError listing every problem found."""
    problems = []
    files = []

    def bytes_of(name):
        try:
            data = read(name)
            files.append(name)
            return data
        except FileNotFoundError:
            problems.append(Problem(name, None, "file is missing"))
        except ValueError as error:  # a path outside the case folder, or a link
            problems.append(Problem(name, None, str(error)))
        return None

    def text_of(name):
        data = bytes_of(name)
        if data is None:
            return None
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            problems.append(Problem(name, None, "file is not UTF-8 text"))
            return None

    settings = _case_settings(text_of(CASE_FILE), problems)
    if settings is None:
        raise CaseError(problems)
    name, reference, travel_file, sources, speed_check, zone, label, vehicles = settings

    travel = {}
    travel_text = None if travel_file is None else text_of(travel_file)
    if travel_text is not None:
        travel = _travel_table(travel_file, travel_text, problems)

    records = []
    for source in sources:
        text = text_of(source.file)
        if text is not None:
            parser = _csv_records if source.kind == "csv" else _statement_records
            records += parser(source, text, problems)

    if speed_check:
        bytes_of(speed_check.video)  # recorded and hashed; frames are read later

    _check_shared_refs(reference, records, problems)
    if vehicles:
        codes, map_file, distance_file = vehicles
        texts = [(file, text_of(file)) for file in (map_file, distance_file)]
        places = {} if texts[0][1] is None else _map(*texts[0], problems)
        distances = {} if texts[1][1] is None else _distances(*texts[1], places, problems)
        vehicles = Vehicles(codes, places, distances)
        _check_vehicles(vehicles, records, problems)
    if problems:
        raise CaseError(problems)
    return Case(name, reference, sources, records, travel, files, speed_check, zone,
                label, vehicles)


def _data_label(case, bad):
    """The kind of data the case file declares. Anything else is refused."""
    origin, simulated = case.get("data_origin"), case.get("simulated")
    if origin is None:
        if simulated is not True:
            bad(f'must say "simulated": true, or "data_origin": "{OWN_MARK}" for a speed'
                " clip you recorded yourself. CaseLens accepts no other data")
        return SIMULATED
    if origin != OWN_MARK:
        bad(f'data_origin can only be "{OWN_MARK}"')
    elif simulated not in (None, False):
        bad(f'cannot be both simulated and "{OWN_MARK}"')
    return OWN_EXPERIMENT


def _case_settings(text, problems):
    if text is None:
        return None

    def bad(message):
        problems.append(Problem(CASE_FILE, None, message))

    try:
        case = json.loads(text)
        label = _data_label(case, bad)  # first, so unmarked data is told so
        own = label == OWN_EXPERIMENT
        name, sources, reference, travel_file = str(case["name"]), [], None, None
        if not own:
            sources = [Source(**{k: str(s[k]) for k in ("file", "kind", "timezone", "module")})
                       for s in case["sources"]]
            reference, travel_file = str(case["reference_source"]), str(case["travel_table"])
    except json.JSONDecodeError as error:
        problems.append(Problem(CASE_FILE, error.lineno, f"not valid JSON: {error.msg}"))
        return None
    except (AttributeError, KeyError, TypeError) as error:
        bad("needs name and, unless it is an own experiment, reference_source,"
            f" travel_table and sources; problem with {error}")
        return None

    if own:
        if any(k in case for k in ("sources", "reference_source", "travel_table", "vehicles")):
            bad("an own experiment holds only a speed clip, no sources, travel table or vehicles")
        if case.get("speed_check") is None:
            bad("an own experiment needs a speed_check")
    speed_check = _speed_check(case.get("speed_check"), bad)
    video = speed_check.video if speed_check else ""
    vehicles = _vehicle_settings(case.get("vehicles"), bad)
    tables = vehicles[1:] if vehicles else ()
    if has_control_characters(name, travel_file or "", video, *tables, *(
            value for s in sources for value in (s.file, s.module))):
        bad("control characters are not allowed in names")
    # One file, one spelling: otherwise it could be listed twice and counted twice.
    names = [s.file for s in sources] + [CASE_FILE]
    if not own:
        names.append(travel_file)
    if speed_check:
        names.append(speed_check.video)
    names += tables
    for file in names:
        if "\\" in file or ":" in file or any(
                not part or part.endswith((".", " ")) for part in file.split("/")):
            bad(f"{file!r} must be a plain path such as folder/file.csv")
    folded = [n.casefold() for n in names]
    for repeated in sorted({n for n in folded if folded.count(n) > 1}):
        bad(f"{repeated} is listed twice")
    for source in sources:
        if source.kind not in ("csv", "text"):
            bad(f"{source.file}: unknown kind {source.kind!r}")
        if len(source.module) > 64 or not source.module:
            bad(f"{source.file}: module must be 1 to 64 characters")
        try:
            ZoneInfo(source.timezone)
        except (KeyError, ValueError):
            bad(f"{source.file}: unknown time zone {source.timezone!r}")
    zone = case.get("timezone", "UTC")
    try:
        ZoneInfo(zone)
    except (KeyError, ValueError, TypeError):
        bad(f"unknown time zone {zone!r}")
    if not own and not any(s.file == reference and s.kind == "csv" for s in sources):
        bad("reference_source must be one of the csv sources")
    if problems:
        return None
    return name, reference, travel_file, sources, speed_check, zone, label, vehicles


def _vehicle_settings(settings, bad):
    """(codes, map file, distance file), or None. The codes are declared, never guessed from the logs."""
    if settings is None:
        return None
    try:
        codes = tuple(str(c) for c in settings["codes"])
        files = str(settings["map"]), str(settings["distances"])
    except (KeyError, TypeError) as error:
        bad(f"vehicles needs codes, map and distances; problem with {error}")
        return None
    if not codes or len(set(codes)) != len(codes) or not all(VEHICLE.fullmatch(c) for c in codes):
        bad("vehicles: codes must be different made-up codes such as VEHICLE-1, never a number plate")
    return codes, *files


def _speed_check(settings, bad):
    if settings is None:
        return None
    try:
        check = SpeedCheck(str(settings["video"]), *(float(settings[k]) for k in (
            "distance_m", "distance_error_m", "claim_kmh_low", "claim_kmh_high")))
    except (KeyError, TypeError, ValueError) as error:
        bad(f"speed_check needs video, distance and claim numbers; problem with {error}")
        return None
    if not 0 <= check.distance_error_m < check.distance_m < float("inf"):
        bad("speed_check: distance must be positive and larger than its error")
    if not 0 <= check.claim_kmh_low <= check.claim_kmh_high < float("inf"):
        bad("speed_check: the claim must be a range from low to high, 0 or more")
    return check


def _to_utc(text, fmt, zone):
    """Local wall time to UTC. Raise ValueError if the time is unclear."""
    try:
        naive = datetime.strptime(text, fmt)
    except ValueError:
        raise ValueError(f"time {text!r} is not in the expected form") from None
    local = naive.replace(tzinfo=zone)
    if local.utcoffset() != local.replace(fold=1).utcoffset():  # a daylight saving change
        back = local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
        if back != naive:
            raise ValueError(f"time {text!r} does not exist in {zone.key}")
        raise ValueError(f"time {text!r} happens twice in {zone.key}")
    return local.astimezone(timezone.utc)


def _check_text(subject, location, description, ref=""):
    if has_control_characters(subject, location, description, ref):
        raise ValueError("control or hidden direction characters are not allowed")
    for label, value, limit in (("subject", subject, 128), ("location", location, 128),
                                ("description", description, 10_000)):
        if not value and label != "description":
            raise ValueError(f"{label} is empty")
        if len(value) > limit:
            raise ValueError(f"{label} is too long (more than {limit} characters)")


def _place(location):
    return None if location.casefold() == "unknown" else location


def _table(name, text, columns, problems):
    """Yield (line number, row dict) for each data row of a CSV file."""
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        if next(reader, None) != columns:
            problems.append(Problem(name, 1, f"columns must be: {','.join(columns)}"))
            return
        line = reader.line_num + 1
        for row in reader:
            if len(row) == len(columns):
                yield line, {k: v.strip() for k, v in zip(columns, row)}
            elif row:  # an empty line holds no data
                problems.append(Problem(name, line, f"needs {len(columns)} values"))
            line = reader.line_num + 1
    except csv.Error as error:
        problems.append(Problem(name, reader.line_num, f"broken CSV: {error}"))


def _csv_records(source, text, problems):
    zone = ZoneInfo(source.timezone)
    records, refs = [], set()
    for line, row in _table(source.file, text, CSV_COLUMNS, problems):
        try:
            at = _to_utc(row["time"], "%Y-%m-%d %H:%M:%S", zone)
            _check_text(row["subject"], row["location"], row["description"], row["ref"])
            if row["ref"] in refs:
                raise ValueError(f"ref {row['ref']} is used twice in this file")
        except ValueError as error:
            problems.append(Problem(source.file, line, str(error)))
            continue
        if row["ref"]:
            refs.add(row["ref"])
        records.append(Record(source.file, line, source.module, row["description"],
                              row["subject"], _place(row["location"]), at, at, row["ref"],
                              "within"))  # a clock reading is one moment
    return records


def _statement_records(source, text, problems):
    zone = ZoneInfo(source.timezone)
    records = []
    for line, content in enumerate(text.splitlines(), start=1):
        if not content.strip() or content.startswith("#"):
            continue
        parts = [part.strip() for part in content.split("|", 4)]
        try:
            if len(parts) != 5:
                raise ValueError("needs 5 parts: when | throughout or within |"
                                 " subject | location | statement")
            when, kind, subject, location, description = parts
            if kind not in ("throughout", "within"):
                raise ValueError(f"must say throughout or within, not {kind!r}")
            start = end = None
            if when != "unknown":
                first, separator, last = when.partition(" - ")
                if not separator:
                    raise ValueError(f"time {when!r} must be 'start - end' or 'unknown'")
                start = _to_utc(first, "%Y-%m-%d %H:%M", zone)
                end = _to_utc(f"{first[:10]} {last}", "%Y-%m-%d %H:%M", zone)
                if end < start:
                    raise ValueError("time range ends before it starts")
            _check_text(subject, location, description)
        except ValueError as error:
            problems.append(Problem(source.file, line, str(error)))
            continue
        records.append(Record(source.file, line, source.module, description,
                              subject, _place(location), start, end, "", kind))
    return records


def _travel_table(name, text, problems):
    travel = {}
    for line, row in _table(name, text, TRAVEL_COLUMNS, problems):
        pair = frozenset((row["from"], row["to"]))
        if len(pair) != 2 or "" in pair or any(p.casefold() == "unknown" for p in pair):
            problems.append(Problem(name, line, "needs two different, known places"))
        elif pair in travel:
            problems.append(Problem(name, line, "this pair of places is listed twice"))
        elif not row["min_seconds"].isdecimal() or int(row["min_seconds"]) < 1:
            problems.append(Problem(name, line, "min_seconds must be a whole number, 1 or more"))
        else:
            travel[pair] = int(row["min_seconds"])
    return travel


def _map(name, text, problems):
    places = {}
    for line, row in _table(name, text, MAP_COLUMNS, problems):
        try:
            at = float(row["x"]), float(row["y"])
        except ValueError:
            at = (math.nan, math.nan)
        place = row["place"]
        if (not place or len(place) > 128 or _place(place) is None or COORDINATES.search(place)
                or has_control_characters(place)):
            problems.append(Problem(name, line, "needs the made-up name of a place, not coordinates"))
        elif place in places:
            problems.append(Problem(name, line, "this place is listed twice"))
        elif not all(0 <= v <= 100 for v in at):
            problems.append(Problem(name, line, "x and y must be numbers from 0 to 100 on the made-up map"))
        else:
            places[place] = at
    return places


def _distances(name, text, places, problems):
    distances = {}
    for line, row in _table(name, text, DISTANCE_COLUMNS, problems):
        pair = frozenset((row["from"], row["to"]))
        if len(pair) != 2 or not pair <= places.keys():
            problems.append(Problem(name, line, "needs two different places that are on the map"))
        elif pair in distances:
            problems.append(Problem(name, line, "this pair of places is listed twice"))
        elif not re.fullmatch(r"[1-9][0-9]{0,8}", row["metres"]):
            problems.append(Problem(name, line, "metres must be a whole number, 1 or more"))
        else:
            distances[pair] = int(row["metres"])
    return distances


def _check_vehicles(vehicles, records, problems):
    """Every vehicle record names a declared code and a place on the made-up map, or an unknown place."""
    for r in records:
        if r.subject not in vehicles.codes:
            if r.subject.casefold().startswith("vehicle"):
                problems.append(Problem(r.source_file, r.source_line,
                                        f"{r.subject} is not one of the vehicle codes in {CASE_FILE}"))
            continue
        if COORDINATES.search(f"{r.location or ''} | {r.description}"):
            problems.append(Problem(r.source_file, r.source_line,
                                    "a vehicle record names a made-up place, never coordinates"))
        elif r.location is not None and r.location not in vehicles.places:
            problems.append(Problem(r.source_file, r.source_line,
                                    f"{r.location} is not on the map of made-up places"))


def _check_shared_refs(reference, records, problems):
    """A ref says two sources saw one event, so subject and place must agree."""
    known = {r.ref: r for r in records if r.ref and r.source_file == reference}
    for record in records:
        other = known.get(record.ref)
        if other and (record.subject, record.location) != (other.subject, other.location):
            problems.append(Problem(
                record.source_file, record.source_line,
                f"ref {record.ref} has another subject or place than {reference}"
                f" line {other.source_line}"))
