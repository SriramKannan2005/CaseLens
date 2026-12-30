"""A small own-experiment case for tests: a MOV file with chosen frame times.

The frames are made up, so these cases test the code and are not results.
"""

import json
import struct

UNEVEN = [0, 33, 67, 100, 140, 167, 200, 290, 320, 353, 390, 420, 450, 490, 520]  # ms


def _atom(kind, *parts):
    body = b"".join(parts)
    return struct.pack(">I4s", len(body) + 8, kind) + body


def _numbers(*values):
    return struct.pack(f">{len(values)}I", *values)


def mov_bytes(times_ms, width=16, height=8, shades=None):
    """Uncompressed QuickTime video. Frame n is a flat grey of brightness n, or shades[n]."""
    count, size = len(times_ms), width * height * 3
    gaps = [b - a for a, b in zip(times_ms, times_ms[1:])] + [33]
    total = sum(gaps)
    matrix = _numbers(0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    kind = _atom(b"ftyp", b"qt  ", _numbers(0), b"qt  ")
    pixels = b"".join(bytes([n]) * size for n in shades or range(count))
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


def own_settings(**changes):
    return {"data_origin": "own experiment", "name": "Test clip",
            "speed_check": {"video": "clip.mov", "distance_m": 2.0, "distance_error_m": 0.05,
                            "claim_kmh_low": 10, "claim_kmh_high": 60}, **changes}


def write_own_case(folder, times_ms=UNEVEN, **changes):
    folder.mkdir()
    (folder / "clip.mov").write_bytes(mov_bytes(times_ms))
    (folder / "case.json").write_text(json.dumps(own_settings(**changes)), encoding="utf-8")
    return folder
