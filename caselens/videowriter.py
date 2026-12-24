"""Write an uncompressed AVI for the SIMULATED test video, without OpenCV."""

import struct


def _chunk(tag, data):
    return tag + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)


def _list(kind, *parts):
    return _chunk(b"LIST", kind + b"".join(parts))


def avi_bytes(frames, width, height, fps):
    """frames: each is width*height*3 bytes, blue green red, top row first."""
    row = width * 3
    padding = b"\0" * (-row % 4)
    # Rows are written top row first (marked by a negative height below), each
    # padded to 4 bytes. The usual bottom-up order crashes OpenCV 5.1 on read.
    images = [b"".join(f[y * row:(y + 1) * row] + padding for y in range(height))
              for f in frames]
    size = len(images[0])

    main = struct.pack("<14I", 1_000_000 // fps, size * fps, 0, 0x10, len(images),
                       0, 1, size, width, height, 0, 0, 0, 0)
    stream = struct.pack("<4s4sIHHIIIIIIiI4h", b"vids", b"DIB ", 0, 0, 0, 0, 1, fps, 0,
                         len(images), size, -1, 0, 0, 0, width, height)
    format_ = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 24, 0, size, 0, 0, 0, 0)
    header = _list(b"hdrl", _chunk(b"avih", main),
                   _list(b"strl", _chunk(b"strh", stream), _chunk(b"strf", format_)))

    movie = _list(b"movi", *(_chunk(b"00db", image) for image in images))
    index, offset = [], 4  # measured from the 'movi' tag
    for image in images:
        index.append(struct.pack("<4sIII", b"00db", 0x10, offset, len(image)))
        offset += 8 + len(image) + len(image) % 2
    body = b"AVI " + header + movie + _chunk(b"idx1", b"".join(index))
    return b"RIFF" + struct.pack("<I", len(body)) + body
