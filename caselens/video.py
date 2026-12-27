"""Read video frames with OpenCV. This is the only use made of OpenCV.

OpenCV is native code, and a bad file can crash it in a way Python cannot
catch. So it runs in a second Python process: a crash ends that process only,
and the video is refused. numpy comes with OpenCV and holds its frames.
"""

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
UNREADABLE = "this is not a video that can be read"
CRASHED = "OpenCV stopped while reading this video, so it was refused"
BOTTOM_UP = ("this video is an uncompressed AVI stored bottom-up, which crashes the"
             " OpenCV version used here, so it was refused; save it in another format")
NOT_TIMED = ("an own experiment clip must be an MP4 or MOV file, because other formats do"
             " not give dependable frame times; see the README for how to convert it")
BAD_TIMES = "this video's frame times are missing or do not increase, so it was refused"
TIMEOUT = 120  # seconds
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
    """OpenCV needs a file, so the bytes that passed the hash check are written to
    a private temporary folder. The frames therefore come from those bytes.
    """
    _refuse_known_crash(data)
    with tempfile.TemporaryDirectory() as folder:
        source, output = os.path.join(folder, "in.avi"), os.path.join(folder, "frames.npy")
        Path(source).write_bytes(data)
        limits = [str(n) for n in (MAX_WIDTH, MAX_HEIGHT, MAX_FRAMES, MAX_BYTES)]
        try:
            done = subprocess.run(DECODER + [source, output, *limits], cwd=ROOT,
                                  capture_output=True, text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise ValueError("reading this video took too long, so it was refused") from None
        if done.returncode == REFUSED:
            raise ValueError(done.stdout.strip())
        if done.returncode != 0:
            raise ValueError(CRASHED)
        frames = numpy.load(output, allow_pickle=False)
        found = json.loads(done.stdout)
        return found["fps"], found["times"], list(frames)


def _decode(source, max_width, max_height, max_frames, max_bytes):
    """Runs in the second process."""
    # Only this reader is known to give the stored frame times.
    capture = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if (capture.get(cv2.CAP_PROP_FRAME_WIDTH) > max_width
                or capture.get(cv2.CAP_PROP_FRAME_HEIGHT) > max_height):
            raise ValueError(TOO_LARGE)
        frames, times, size = [], [], 0
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            size += frame.nbytes
            height, width = frame.shape[:2]
            if (width > max_width or height > max_height or size > max_bytes
                    or len(frames) >= max_frames):
                raise ValueError(TOO_LARGE)
            frames.append(frame)
            times.append(capture.get(cv2.CAP_PROP_POS_MSEC) / 1000)
    finally:
        capture.release()
    if not frames or fps <= 0:
        raise ValueError(UNREADABLE)
    return fps, times, frames


if __name__ == "__main__":
    import cv2

    try:
        rate, seconds, decoded = _decode(sys.argv[1], *map(int, sys.argv[3:]))
    except ValueError as error:
        print(error)
        raise SystemExit(REFUSED)
    numpy.save(sys.argv[2], numpy.stack(decoded), allow_pickle=False)
    print(json.dumps({"fps": rate, "times": seconds}))
