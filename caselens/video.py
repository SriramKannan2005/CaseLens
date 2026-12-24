"""Read video frames with OpenCV. This is the only use made of OpenCV."""

import os
import tempfile

import cv2

# A small file can decode into a huge one, so the decoded output is limited.
MAX_WIDTH, MAX_HEIGHT = 1920, 1080
MAX_FRAMES = 3000  # two minutes at 25 frames per second
MAX_BYTES = 500_000_000
TOO_LARGE = "this video is too large for the speed check"


def read_frames(data):
    """Return (frames per second, list of frames) from a video's bytes.

    OpenCV needs a file, so the bytes that passed the hash check are written to
    a private temporary file. The frames therefore come from those bytes.
    """
    handle, path = tempfile.mkstemp(suffix=".avi")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        capture = cv2.VideoCapture(path)
        try:
            fps = capture.get(cv2.CAP_PROP_FPS)
            if (capture.get(cv2.CAP_PROP_FRAME_WIDTH) > MAX_WIDTH
                    or capture.get(cv2.CAP_PROP_FRAME_HEIGHT) > MAX_HEIGHT):
                raise ValueError(TOO_LARGE)
            frames, size = [], 0
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                size += frame.nbytes
                height, width = frame.shape[:2]
                if (width > MAX_WIDTH or height > MAX_HEIGHT or size > MAX_BYTES
                        or len(frames) >= MAX_FRAMES):
                    raise ValueError(TOO_LARGE)
                frames.append(frame)
        finally:
            capture.release()
    finally:
        os.unlink(path)
    if not frames or fps <= 0:
        raise ValueError("this is not a video that can be read")
    return fps, frames
