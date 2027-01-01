"""Read video frames with OpenCV. Only measure_video.py uses it for anything else: to write test copies.

OpenCV is native code, and a bad file can crash it in a way Python cannot
catch. So it runs in a second Python process: a crash ends that process only,
and the video is refused. numpy comes with OpenCV and holds its frames.
"""

import hashlib
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy

# A small file can decode into a huge one, so the decoded output is limited.
MAX_WIDTH, MAX_HEIGHT = 1920, 1080
MAX_FRAMES = 3000  # two minutes at 25 frames per second
MAX_BYTES = 500_000_000
TOO_LARGE = "this video is too large for the speed check"
# The file checks go through a video one frame at a time, so they take longer ones.
SCAN_LIMITS = (4096, 2304, 9000, 200_000_000_000)  # five minutes at 30 frames per second
TOO_LONG = "this video is too large for the file checks: at most 4096 x 2304 and 9000 frames"
NO_FRAME = "this video has no frame with that number"
UNREADABLE = "this is not a video that can be read"
CRASHED = "OpenCV stopped while reading this video, so it was refused"
BOTTOM_UP = ("this video is an uncompressed AVI stored bottom-up, which crashes the"
             " OpenCV version used here, so it was refused; save it in another format")
NOT_TIMED = ("an own experiment clip must be an MP4 or MOV file, because other formats do"
             " not give dependable frame times; see the README for how to convert it")
BAD_TIMES = "this video's frame times are missing or do not increase, so it was refused"
TIMEOUT = 120  # seconds
SCAN_TIMEOUT = 600
DECODER = [sys.executable, "-m", "caselens.video"]
ROOT = Path(__file__).resolve().parent.parent
REFUSED = 3  # the decoder's exit code when it prints a reason


def _refuse_known_crash(data):
    """Refuse the one format known to crash, without giving it to OpenCV."""
    if data[:4] != b"RIFF" or data[8:12] != b"AVI ":
        return
    stream = data.find(b"vids")
    header = data.find(b"strf", stream) if stream >= 0 else -1
    if header < 0 or len(data) < header + 28:
        return
    # after the tag and chunk size: size, width, height, planes, bits, compression
    height, _, _, compression = struct.unpack_from("<iHHI", data, header + 16)
    if compression == 0 and height > 0:
        raise ValueError(BOTTOM_UP)


def read_frames(data):
    """Return (frames per second, list of frames) from a video's bytes."""
    fps, _, frames = _read(data)
    return fps, frames


def read_timed_frames(data):
    """Return (time of each frame in seconds, list of frames) for an MP4 or MOV file.

    Phones do not record at a steady rate, so the frames per second in the file is
    only an average. These are the times stored with each frame instead.
    """
    if data[4:8] != b"ftyp":
        raise ValueError(NOT_TIMED)
    _, times, frames = _read(data)
    check_times(times)
    return times, frames


def check_times(times):
    if not all(map(math.isfinite, times)) or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError(BAD_TIMES)


def _read(data):
    found, frames = _run(data, "read", (MAX_WIDTH, MAX_HEIGHT, MAX_FRAMES, MAX_BYTES), TIMEOUT)
    return found["fps"], found["times"], list(frames)


def scan(data):
    """(time of each frame in seconds, a hash of each decoded frame), without keeping any."""
    found, _ = _run(data, "scan", SCAN_LIMITS, SCAN_TIMEOUT)
    return found["times"], found["hashes"]


def read_some(data, numbers):
    """{number: frame} for some frames. All are decoded in order, because seeking can miss."""
    found, frames = _run(data, "some", SCAN_LIMITS, SCAN_TIMEOUT, sorted(set(numbers)))
    return dict(zip(found["numbers"], frames))


def _run(data, task, limits, timeout, more=()):
    """OpenCV needs a file, so the bytes that passed the hash check are written to
    a private temporary folder. The frames therefore come from those bytes.
    """
    _refuse_known_crash(data)
    with tempfile.TemporaryDirectory() as folder:
        source, output = os.path.join(folder, "in.avi"), os.path.join(folder, "frames.npy")
        Path(source).write_bytes(data)
        try:
            done = subprocess.run(DECODER + [source, output, task, *map(str, (*limits, *more))],
                                  cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ValueError("reading this video took too long, so it was refused") from None
        if done.returncode == REFUSED:
            raise ValueError(done.stdout.strip())
        if done.returncode != 0:
            raise ValueError(CRASHED)
        frames = numpy.load(output, allow_pickle=False) if os.path.exists(output) else []
        return json.loads(done.stdout), frames


def _frames(source, limits, too_large):
    """Runs in the second process: each frame with its time in seconds."""
    max_width, max_height, max_frames, max_bytes = limits
    # Only this reader is known to give the stored frame times.
    capture = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
    try:
        if (capture.get(cv2.CAP_PROP_FRAME_WIDTH) > max_width
                or capture.get(cv2.CAP_PROP_FRAME_HEIGHT) > max_height):
            raise ValueError(too_large)
        count, size, fps = 0, 0, capture.get(cv2.CAP_PROP_FPS)
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            count, size = count + 1, size + frame.nbytes
            height, width = frame.shape[:2]
            if width > max_width or height > max_height or size > max_bytes or count > max_frames:
                raise ValueError(too_large)
            yield fps, capture.get(cv2.CAP_PROP_POS_MSEC) / 1000, frame
    finally:
        capture.release()
    if not count or fps <= 0:
        raise ValueError(UNREADABLE)


def _work(source, output, task, numbers):
    limits, wanted = numbers[:4], set(numbers[4:])
    times, kept, hashes = [], [], []
    fps = 0
    for n, (fps, time, frame) in enumerate(_frames(source, limits, TOO_LARGE if task == "read"
                                                   else TOO_LONG)):
        times.append(time)
        if task == "scan":
            hashes.append(hashlib.blake2b(frame.tobytes(), digest_size=16).hexdigest())
        elif task == "read" or n in wanted:
            kept.append(frame)
            if len(kept) == len(wanted):  # never true for "read", where nothing is wanted
                break
    if task == "some" and len(kept) != len(wanted):
        raise ValueError(NO_FRAME)
    if kept:
        numpy.save(output, numpy.stack(kept), allow_pickle=False)
    return {"fps": fps, "times": times, "hashes": hashes, "numbers": sorted(wanted)}


if __name__ == "__main__":
    import cv2

    try:
        result = _work(*sys.argv[1:4], [int(n) for n in sys.argv[4:]])
    except ValueError as error:
        print(error)
        raise SystemExit(REFUSED)
    print(json.dumps(result))
