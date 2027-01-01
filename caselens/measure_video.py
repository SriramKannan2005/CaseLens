"""Measure the picture checks on video, by the rules in DECISIONS.md. It shows nothing on any screen.

    python -m caselens.measure_video plan CLIPS OUT --my-own-clips --compressed
                                                     choose 6 and 4 clips, before any result
    python -m caselens.measure_video thresholds OUT                  look at the 6, and write the threshold down
    python -m caselens.measure_video test OUT                        look at the 4, once

    python -m caselens.measure_video generate CLIPS   ten made-up videos, only to see that the script works

Untouched controls and copies with a planted fault go through the same writer. Each step writes one file and
refuses to write it again, so that nothing is tuned on the 4 test clips. OUT belongs under data/, not in Git.

With --compressed, OpenCV writes the copies. This script is the only place where OpenCV writes a video. A copy is
made in a temporary folder outside the project and deleted at once. The clips themselves are only read.
"""

import argparse
import hashlib
import json
import random
import struct
import tempfile
from pathlib import Path

import numpy

from caselens import filechecks, video, videofacts, videoscores
from caselens.videowriter import mov_bytes

ROOT = Path(__file__).resolve().parent.parent
OWN, GENERATED = "OWN EXPERIMENT DATA", "GENERATED VIDEOS"
SET, TEST = 6, 4
ENCODER = "uncompressed QuickTime, written by caselens/videowriter.py, with the clip's own frame times"
COMPRESSED = "MPEG-4 (mp4v), written by OpenCV at its default quality, with the clip's own frame times"
MAX_FRAMES, MAX_PART = 90, 400_000_000  # frames, bytes: what is taken from the start of each clip
CONTROL = "untouched control"
FAULTS = ("patch from the same frame", "patch from another clip", "repeated frames", "missing frames")
SCORE, REPEATS, BREAKS = "highest frame score", "repeated frames listed", "missing frames or time jump listed"
CHECKS = (SCORE, REPEATS, BREAKS)
RULE = "the highest score of the 6 untouched controls; only a higher score counts"
MADE_HERE = "GENERATED.json"
ENDINGS = (".mov", ".mp4", ".m4v", ".avi")
LIMITS = ("These results come from one phone, 10 clips and faults planted by our own script, so they do not show how"
          " real edited footage would be judged. {copies} Four test clips are far too few for an error rate.")
COPIES = {ENCODER: "The copies are uncompressed, and an edited clip is usually compressed again, which can hide a"
                   " fault.",
          COMPRESSED: "The copies were compressed once more, by one encoder at one quality. Phones and editing"
                      " programs use others."}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _keep(path, content):
    """Write a step once. A second time is refused."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        json.dump(content, file, indent=2)
    return content


def _load(out, name, before):
    path = Path(out) / name
    if not path.is_file():
        raise ValueError(f"make the {before} first")
    return json.loads(path.read_text("utf-8")), _sha(path.read_bytes())


# The clips

def generate(folder):
    """Ten small made-up videos: a drawn background with noise and a moving block."""
    folder = Path(folder)
    folder.mkdir(parents=True)
    made = {}
    for n in range(SET + TEST):
        rng = numpy.random.default_rng(n)
        ground = numpy.add.outer(numpy.arange(48) * 2, numpy.arange(64)) + int(rng.integers(20, 60))
        ground = numpy.repeat(ground[:, :, None], 3, 2)
        frames, times = [], [0]
        for f in range(30):
            picture = ground + rng.integers(-8, 9, ground.shape)
            picture[10:20, 5 + f:15 + f] = 200
            frames.append(picture.clip(0, 255).astype(numpy.uint8).tobytes())
            times.append(times[-1] + int(rng.integers(30, 38)))
        data = mov_bytes(times[:-1], 64, 48, frames=frames)
        (folder / f"generated-{n:02}.mov").write_bytes(data)
        made[f"generated-{n:02}.mov"] = _sha(data)
    (folder / MADE_HERE).write_text(json.dumps(made), "utf-8")
    return folder


def plan(clips, out, own=False, compressed=False):
    """Choose the 6 and the 4 from the hashes alone, and write it down before any result."""
    clips = Path(clips).resolve()
    found = [{"name": p.name, "sha256": _sha(p.read_bytes())} for p in sorted(clips.iterdir())
             if p.suffix.lower() in ENDINGS]
    if len(found) != SET + TEST:
        raise ValueError(f"the folder must hold exactly {SET + TEST} clips, and it holds {len(found)}")
    if len({c["sha256"] for c in found}) != len(found):
        raise ValueError("the clips must all be different")
    listed = clips / MADE_HERE
    generated = listed.is_file() and set(json.loads(listed.read_text("utf-8")).values()) >= {
        c["sha256"] for c in found}
    if not (generated or own):
        raise ValueError(f"confirm with --my-own-clips that each one is: {filechecks.CLIP_RULE}")
    found.sort(key=lambda c: c["sha256"])
    random.Random("caselens video measurement").shuffle(found)
    return _keep(Path(out) / "plan.json", {
        "origin": GENERATED if generated else OWN, "folder": str(clips),
        "encoder": COMPRESSED if compressed else ENCODER,
        "set": found[:SET], "test": found[SET:], "faults": FAULTS, "checks": CHECKS, "threshold_rule": RULE})


def _open(plan_, clip):
    path = Path(plan_["folder"]) / clip["name"]
    if _sha(path.read_bytes()) != clip["sha256"]:
        raise ValueError(f"{clip['name']} has changed since the plan was made")
    return read_part(path)


def read_part(path):
    """(times in ms, frames as red green blue) of the start of a clip, with an even width."""
    data = Path(path).read_bytes()
    times, _ = video.scan(data)
    first = video.read_some(data, [0])[0]
    many = min(len(times), MAX_FRAMES, MAX_PART // first.nbytes)
    if many < 20:
        raise ValueError(f"{Path(path).name} has fewer than 20 frames that can be used")
    frames = video.read_some(data, range(many))
    ms = [round(1000 * (t - times[0])) for t in times[:many]]
    if any(b <= a for a, b in zip(ms, ms[1:])):
        raise ValueError(f"{Path(path).name}: the frame times do not go on")
    return ms, [frames[n][:, :frames[n].shape[1] // 2 * 2, ::-1].copy() for n in range(many)]


# Compressed copies

def _with_times(data, times_ms):
    """An MP4 from OpenCV, which has one steady rate, with the time of each frame put in its place."""
    scale = 0

    def walk(body):
        nonlocal scale
        at, made = 0, []
        while at < len(body):
            size, kind = struct.unpack_from(">I4s", body, at)
            if size < 8 or at + size > len(body) or kind == b"ctts":
                raise ValueError("OpenCV wrote a file that this script cannot put the frame times in")
            inside = body[at + 8:at + size]
            at += size
            if kind in (b"moov", b"trak", b"mdia", b"minf", b"stbl"):
                inside = walk(inside)
            elif kind == b"edts":  # it holds the length at the steady rate
                continue
            elif kind == b"mdhd":
                scale, = struct.unpack_from(">I", inside, 20 if inside[0] else 12)
            elif kind == b"stts":
                ticks = [round(t * scale / 1000) for t in times_ms]
                gaps = [b - a for a, b in zip(ticks, ticks[1:])]
                inside = struct.pack(f">{2 + 2 * len(ticks)}I", 0, len(ticks),
                                     *(n for gap in [*gaps, gaps[-1]] for n in (1, gap)))
            made.append(struct.pack(">I4s", len(inside) + 8, kind) + inside)
        return b"".join(made)

    if data.find(b"moov") < data.find(b"mdat"):  # the table grows, so the pictures must come before it
        raise ValueError("OpenCV wrote a file that this script cannot put the frame times in")
    return walk(data)


def compressed(times_ms, width, height, frames):
    """One copy, compressed by OpenCV. frames: as for mov_bytes. It is read back before it is used."""
    import cv2

    if Path(tempfile.gettempdir()).resolve().is_relative_to(ROOT):
        raise ValueError("the temporary folder must be outside the project folder")
    rate = 1000 * (len(times_ms) - 1) / (times_ms[-1] - times_ms[0])
    high = height // 2 * 2  # the encoder takes even sizes only
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "copy.mp4"
        writer = cv2.VideoWriter(str(path), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"mp4v"), rate, (width, high))
        try:
            if not writer.isOpened():
                raise ValueError("OpenCV cannot write a compressed video on this computer")
            for frame in frames:
                picture = numpy.frombuffer(frame, numpy.uint8).reshape(height, width, 3)
                writer.write(picture[:high, :, ::-1].copy())
        finally:
            writer.release()
        data = _with_times(path.read_bytes(), times_ms)
    back, _ = video.scan(data)
    if len(back) != len(times_ms) or any(abs(1000 * (b - back[0]) - (t - times_ms[0])) > 1
                                         for b, t in zip(back, times_ms)):
        raise ValueError("a compressed copy does not have the frames and times that were written")
    return data


WRITERS = {ENCODER: mov_bytes, COMPRESSED: compressed}


# Planted faults. The first half of a clip is never touched.

def copies(part, other, name, write=mov_bytes):
    """{what it is: the video} for the untouched control and one copy for each fault, in one format."""
    times, frames = part
    rng = random.Random(f"faults-{name}")
    height, width = frames[0].shape[:2]
    high, wide = height // 4, width // 4
    half = len(frames) // 2

    def patched(source):
        y, x = rng.randrange(height // 2 - high), rng.randrange(width - wide)
        to_y, to_x = height // 2 + rng.randrange(height // 2 - high), rng.randrange(width - wide)
        made = [f.copy() for f in frames]
        for n in range(half, len(made)):
            from_ = source[n % len(source)]
            piece = from_[y * from_.shape[0] // height:, x * from_.shape[1] // width:][:high, :wide]
            made[n][to_y:to_y + piece.shape[0], to_x:to_x + piece.shape[1]] = piece
        return made

    held, cut = rng.randrange(half, len(frames) - 7), rng.randrange(half, len(frames) - 7)
    many = rng.randint(3, 5)
    versions = {CONTROL: (times, frames),
                FAULTS[0]: (times, patched(frames)),
                FAULTS[1]: (times, patched(other[1])),
                FAULTS[2]: (times, [frames[held] if held < n <= held + many else f
                                    for n, f in enumerate(frames)]),
                FAULTS[3]: (times[:cut + 1] + times[cut + 1 + many:], frames[:cut + 1] + frames[cut + 1 + many:])}
    return {what: write(t, width, height, frames=[f.tobytes() for f in fs])
            for what, (t, fs) in versions.items()}


# The checks

def frame_score(data, facts):
    """The highest score that ForensiX gives a sampled frame. This is not the switch that shows scores."""
    found = [f["score"] for f in videoscores.check(data, facts)["frames"] if f["score"] is not None]
    if not found:
        raise ValueError("no frame could be scored")
    return max(found)


def _look(plan_, clips):
    """{clip: {copy: {check: what it gave}}}. Each clip gets its patch from the next one of its group."""
    parts = {c["name"]: _open(plan_, c) for c in clips}
    names, seen = list(parts), {}
    for n, name in enumerate(names):
        made = copies(parts[name], parts[names[(n + 1) % len(names)]], name, WRITERS[plan_["encoder"]])
        seen[name] = {}
        for what, data in made.items():
            facts = videofacts.examine(data)
            seen[name][what] = {SCORE: frame_score(data, facts), REPEATS: bool(facts["repeats"] or facts["again"]),
                                BREAKS: bool(facts["breaks"])}
    return seen


def thresholds(out):
    """Look at the 6 clips, and write the threshold down."""
    out = Path(out)
    plan_, digest = _load(out, "plan.json", "plan")
    if (out / "thresholds.json").exists():
        raise FileExistsError("the threshold is already written down")
    seen = _look(plan_, plan_["set"])
    controls = [v[CONTROL][SCORE] for v in seen.values()]
    return _keep(out / "thresholds.json", {"plan": digest, "rule": RULE, "threshold": max(controls),
                                           "controls": controls, "seen": seen})


def _marks(plan_, seen, threshold):
    """[(copy, check, times it was marked)]"""
    return [(what, check, sum(v[what][check] > threshold if check == SCORE else v[what][check]
                              for v in seen.values()))
            for what in (CONTROL, *plan_["faults"]) for check in plan_["checks"]]


def test(out):
    """Look at the 4 test clips, once, with the threshold that was written down before."""
    out = Path(out)
    plan_, digest = _load(out, "plan.json", "plan")
    kept, kept_digest = _load(out, "thresholds.json", "thresholds")
    if kept["plan"] != digest:
        raise ValueError("the plan has changed since the thresholds were written down")
    if (out / "test.json").exists():
        raise FileExistsError("the 4 test clips were already used. They cannot be used again")
    seen = _look(plan_, plan_["test"])
    copies_ = 1 + len(plan_["faults"])
    if plan_["origin"] == GENERATED:
        text = (f"**{GENERATED}.** The script ran from start to end: {TEST} test videos, {copies_} copies of each,"
                f" {len(CHECKS)} checks on every copy. No accuracy is given, because drawn videos say nothing about"
                " real clips.\n")
        result = {"plan": digest, "thresholds": kept_digest, "origin": GENERATED, "ran": len(seen) * copies_}
    else:
        marks = _marks(plan_, seen, kept["threshold"])
        rows = "".join(f"| {what} | {check} | {n} of {TEST} |\n" for what, check, n in marks)
        text = (f"**{OWN}.** {LIMITS.format(copies=COPIES[plan_['encoder']])}\n\nThreshold for the frame score:"
                f" {kept['threshold']:.4f}, {kept['rule']}."
                f" It was written down before these {TEST} clips were looked at. Copies written as:"
                f" {plan_['encoder']}.\n\nOn the untouched controls, everything that was marked counts as"
                f" one of the false alarms.\n\n| copy | check | marked |\n|---|---|---|\n{rows}")
        result = {"plan": digest, "thresholds": kept_digest, "origin": OWN, "marks": marks, "seen": seen}
    _keep(out / "test.json", result)
    (out / "test.md").write_text(text, "utf-8")
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description="Measure the picture checks on 10 clips.")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("generate").add_argument("clips")
    planned = steps.add_parser("plan")
    planned.add_argument("clips")
    planned.add_argument("out")
    planned.add_argument("--my-own-clips", action="store_true", help=filechecks.CLIP_RULE)
    planned.add_argument("--compressed", action="store_true", help="let OpenCV compress every copy, controls too")
    for name in ("thresholds", "test"):
        steps.add_parser(name).add_argument("out")
    args = parser.parse_args(argv)
    try:
        if args.step == "generate":
            print(f"Made in {generate(args.clips)}")
        elif args.step == "plan":
            made = plan(args.clips, args.out, args.my_own_clips, args.compressed)
            print(f"{made['origin']}. Copies: {made['encoder']}."
                  f" For the threshold: {', '.join(c['name'] for c in made['set'])}."
                  f" For the test: {', '.join(c['name'] for c in made['test'])}.")
        elif args.step == "thresholds":
            thresholds(args.out)
            print("The threshold is written down. The test comes next, and can be run once.")
        else:
            print(test(args.out))
    except (ValueError, OSError) as error:
        parser.exit(1, f"Stopped: {error}\n")


if __name__ == "__main__":
    main()
