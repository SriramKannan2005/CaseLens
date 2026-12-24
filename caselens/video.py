"""Read video frames with OpenCV. This is the only use made of OpenCV."""

import os
import tempfile

import cv2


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
            frames = []
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                frames.append(frame)
        finally:
            capture.release()
    finally:
        os.unlink(path)
    if not frames or fps <= 0:
        raise ValueError("this is not a video that can be read")
    return fps, frames
