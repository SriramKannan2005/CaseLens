"""Write uncompressed AVI and QuickTime files for SIMULATED test videos, without OpenCV."""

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


def _atom(kind, *parts):
    body = b"".join(parts)
    return struct.pack(">I4s", len(body) + 8, kind) + body


def _numbers(*values):
    return struct.pack(f">{len(values)}I", *values)


def mov_bytes(times_ms, width=16, height=8, shades=None, frames=None):
    """Uncompressed QuickTime video. Frame n is a flat grey of brightness n, or shades[n].

    frames: the pictures instead, each width*height*3 bytes, red green blue, top row first. An even width.
    """
    count, size = len(times_ms), width * height * 3
    gaps = [b - a for a, b in zip(times_ms, times_ms[1:])] + [33]
    total = sum(gaps)
    matrix = _numbers(0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    kind = _atom(b"ftyp", b"qt  ", _numbers(0), b"qt  ")
    pixels = b"".join(frames or (bytes([n]) * size for n in shades or range(count)))
    entry = _atom(b"raw ", bytes(6), struct.pack(">H", 1), bytes(16),
                  struct.pack(">HH", width, height), _numbers(72 << 16, 72 << 16, 0),
                  struct.pack(">H", 1), bytes(32), struct.pack(">Hh", 24, -1))
    table = _atom(
        b"stbl", _atom(b"stsd", _numbers(0, 1), entry),
        _atom(b"stts", _numbers(0, count, *(n for gap in gaps for n in (1, gap)))),
        _atom(b"stsc", _numbers(0, 1, 1, count, 1)), _atom(b"stsz", _numbers(0, size, count)),
        _atom(b"stco", _numbers(0, 1, len(kind) + 8)))
    reference = _atom(b"dinf", _atom(b"dref", _numbers(0, 1), _atom(b"url ", _numbers(1))))
    media = _atom(
        b"mdia", _atom(b"mdhd", _numbers(0, 0, 0, 1000, total, 0)),
        _atom(b"hdlr", _numbers(0), b"mhlrvide", bytes(13)),
        _atom(b"minf", _atom(b"vmhd", _numbers(1, 0, 0)), reference, table))
    track = _atom(b"trak", _atom(
        b"tkhd", _numbers(15, 0, 0, 1, 0, total, 0, 0, 0, 0), matrix,
        _numbers(width << 16, height << 16)), media)
    movie = _atom(b"moov", _atom(b"mvhd", _numbers(0, 0, 0, 1000, total, 0x10000, 0x1000000,
                                                 0, 0), matrix, bytes(24), _numbers(2)), track)
    return kind + _atom(b"mdat", pixels) + movie
