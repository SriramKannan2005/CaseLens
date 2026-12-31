"""Facts about a video: what its container says, repeated frames, and breaks in the frame times.

Fixed descriptions of what is stored in the file. None of them says why, and none is a flag, a
score or a finding: recorders drop and repeat frames, and people cut and convert clips every day.
"""

from statistics import median

from caselens.container import read_container
from caselens.video import scan

GAP = 1.5  # a gap this many times the usual one is listed
JUMP = 1.0  # seconds: a longer one is called a jump
RUN = 3  # a sequence of at least this many frames that appeared before is listed
SHOWN = 50  # of each kind; the number found is always stated
REPEATS = ("Only frames whose decoded picture is exactly the same are listed. A still scene gives this"
           " too, and in a copy that was encoded again a repeated frame may differ a little and is"
           " then not found.")
TIMES = (f"A gap is listed from {GAP:g} times the usual one. A phone records at an uneven rate, so a gap"
         " can be normal.")
NO_TIMES = ("Cannot be checked: this format holds no time for each frame, only one rate for the whole"
            " file.")
MEANING = ("These are facts about how the file is stored. They do not say that anything was changed, or"
           " that nothing was.")


def examine(data):
    """Everything that is recorded about one video, as plain values."""
    container = read_container(data)
    times, hashes = scan(data)
    return {"container": container, "decoded": len(times), "repeats": repeats(hashes),
            "again": seen_before(hashes),
            "times": [round(t, 4) for t in times] if container["timed"] else None,
            "breaks": breaks(times) if container["timed"] else None}


def repeats(hashes):
    """[first, last] of each run of frames that are the same picture, one after another."""
    runs, start = [], 0
    for n in range(1, len(hashes) + 1):
        if n == len(hashes) or hashes[n] != hashes[start]:
            if n - start > 1:
                runs.append([start, n - 1])
            start = n
    return runs


def seen_before(hashes):
    """[first, last, where it was first seen] of each longer sequence that is there twice.

    A still picture is not a sequence, so at least two different frames must be in it.
    """
    first, found, n = {}, [], 0
    while n < len(hashes):
        at = first.setdefault(hashes[n], n)
        length = 0
        if at < n:
            while (n + length < len(hashes) and at + length < n
                   and hashes[n + length] == hashes[at + length]):
                length += 1
        if length >= RUN and len(set(hashes[n:n + length])) > 1:
            found.append([n, n + length - 1, at])
            n += length
        else:
            n += 1
    return found


def breaks(times):
    """Where the time from one frame to the next is long or goes back.

    Each is {after, seconds, kind, missing}. missing: how many frames of the usual length fit in.
    """
    gaps = [b - a for a, b in zip(times, times[1:])]
    forward = [g for g in gaps if g > 0]
    if not forward:
        return []
    usual, found = median(forward), []
    for n, gap in enumerate(gaps):
        if gap <= 0:
            found.append({"after": n, "seconds": round(gap, 4), "kind": "goes back", "missing": None})
        elif gap >= GAP * usual:
            found.append({"after": n, "seconds": round(gap, 4),
                          "kind": "jump" if gap >= JUMP else "gap",
                          "missing": max(1, round(gap / usual) - 1)})
    return found


def at(seconds):
    return "time not stored" if seconds is None else f"{seconds:.3f} s"


def _many(number, one, many=None):
    return f"{number} {one if number == 1 else many or one + 's'}"


def _listed(found, line):
    lines = [line(f) for f in found[:SHOWN]]
    return lines + ([f"and {len(found) - SHOWN} more"] if len(found) > SHOWN else [])


def _break(found):
    where = f"After frame {found['after']}: "
    if found["kind"] == "goes back":
        return where + f"the time does not go on ({found['seconds']:g} s)"
    return (where + f"{'time jump' if found['kind'] == 'jump' else 'gap'} of {found['seconds']:g} s,"
            f" long enough for about {_many(found['missing'], 'more frame')}")


def words(facts):
    """[(heading, short result, lines, note), ...] for the screen and the report."""
    container, decoded = facts["container"], facts["decoded"]
    declared, empty = container["frames"], container["empty"]
    counts = [f"Frames that could be decoded: {decoded}",
              f"Frames according to the file: {'not stated' if declared is None else declared}"]
    if empty is not None:
        counts.append(f"Entries without a picture, which some recorders write for a dropped frame: {empty}")
    if not container["complete"]:
        counts.append("The file's own tables could not be read to the end.")
    differ = declared is not None and declared != decoded
    same, again = facts["repeats"], facts["again"]
    listed = _listed(same, lambda r: f"Frames {r[0]} to {r[1]} are the same picture") + _listed(
        again, lambda r: f"Frames {r[0]} to {r[1]} are the same as the {r[1] - r[0] + 1} from"
                         f" frame {r[2]}")
    parts = [
        ("Frame count", "The two counts differ" if differ else "Nothing to list" if declared is not None
         and not empty else "See the counts", counts, ""),
        ("Repeated frames", f"{_many(len(same) + len(again), 'place')} listed" if listed
         else "None found", listed, REPEATS)]
    found = facts["breaks"]
    if found is None:
        parts.append(("Missing frames and time jumps", "Cannot be checked", [], NO_TIMES))
    else:
        parts.append(("Missing frames and time jumps", f"{_many(len(found), 'place')} listed" if found
                      else "None found", _listed(found, _break), TIMES))
    return parts
