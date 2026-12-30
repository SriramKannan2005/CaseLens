"""What a video file says about itself, read from its own tables without a decoder.

MP4 and MOV files are made of nested atoms, AVI files of nested chunks. Every size in them
is checked before it is used, and a table that cannot be read ends the reading, never the
program. These are statements in the file, and a file can say anything.

Location data is not looked for, so it is neither shown nor stored.
"""

import struct
from datetime import datetime, timedelta, timezone

MP4, AVI = "MP4 or MOV", "AVI"
EPOCH_1904 = datetime(1904, 1, 1, tzinfo=timezone.utc)
NOT_STATED = "not stated"
NO_TIME = "not stated (zero)"
INSIDE = (b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"udta")
MAX_ATOMS = 10_000  # a file with more is not read further
SHOWN = 80  # characters of a text in the file
INCOMPLETE = "The file's own tables could not be read to the end."


def container_of(data):
    """MP4, AVI or None. The name of the file is not used."""
    if data[4:8] == b"ftyp":
        return MP4
    return AVI if data[:4] == b"RIFF" and data[8:12] == b"AVI " else None


def read_container(data):
    """{facts: [[name, value], ...], frames, empty, timed}. frames: how many the file says it has.

    empty: AVI entries without a picture. timed: whether each frame has its own time.
    """
    kind = container_of(data)
    if kind is None:
        raise ValueError("this is not an MP4, MOV or AVI file")
    found = _mp4(data) if kind == MP4 else _avi(data)
    return {**found, "format": kind, "timed": kind == MP4}


def _text(raw):
    """A text of the file as printable characters on one line."""
    words = raw.decode("utf-8", "replace").split("\0")[0]
    return "".join(c if c.isprintable() else " " for c in words).strip()[:SHOWN]


class _Reader:
    def __init__(self, data):
        self.data, self.count, self.complete = memoryview(data), 0, True

    def unpack(self, form, at):
        return struct.unpack_from(form, self.data, at)

    def atoms(self, start, end):
        """(kind, start, end) of each atom between two places."""
        while start + 8 <= end:
            self.count += 1
            size, kind = self.unpack(">I4s", start)
            head = 8
            if size == 1 and start + 16 <= end:
                size, head = self.unpack(">Q", start + 8)[0], 16
            elif size == 0:
                size = end - start
            if size < head or start + size > end or self.count > MAX_ATOMS:
                self.complete = False
                return
            yield kind, start + head, start + size
            start += size

    def tree(self, start, end):
        """Every atom with its path, going into those that hold others."""
        waiting = [((), start, end)]
        while waiting:
            path, start, end = waiting.pop()
            for kind, first, last in self.atoms(start, end):
                yield path, kind, first, last
                if kind in INSIDE and len(path) < 8:
                    waiting.append((path + ((kind, first),), first, last))


def _seconds(ticks, scale):
    return f"{ticks / scale:.3f} s" if scale else NOT_STATED


def _moment(ticks):
    if not ticks:
        return NO_TIME
    try:
        return f"{EPOCH_1904 + timedelta(seconds=ticks):%Y-%m-%d %H:%M:%S} UTC"
    except OverflowError:
        return "not a usable time"


def _mp4(data):
    reader, tracks, facts, software, last = _Reader(data), {}, [], [], []
    for path, kind, first, end in reader.tree(0, len(data)):
        track = next((tracks.setdefault(at, {}) for name, at in path if name == b"trak"), None)
        try:
            if kind == b"ftyp":
                facts.append(["File brand", _text(bytes(data[first:first + 4])) or NOT_STATED])
            elif kind in (b"mvhd", b"mdhd"):
                long = data[first] == 1
                made, changed, scale, length = reader.unpack(">QQIQ" if long else ">IIII", first + 4)
                if kind == b"mdhd" and track is not None:
                    track["length"] = _seconds(length, scale)
                elif kind == b"mvhd":
                    last += [["Made, as the file says", _moment(made)],
                             ["Changed, as the file says", _moment(changed)],
                             ["Length, as the file says", _seconds(length, scale)]]
            elif kind == b"hdlr" and track is not None and path[-1][0] == b"mdia":
                track["kind"] = _text(bytes(data[first + 8:first + 12]))
            elif kind == b"stsd" and track is not None:
                track["codec"] = _text(bytes(data[first + 12:first + 16])) or NOT_STATED
                track["size"] = reader.unpack(">HH", first + 40)
            elif kind == b"stsz" and track is not None:
                track["frames"] = reader.unpack(">I", first + 8)[0]
            elif kind == b"elst" and track is not None:
                track["edits"] = reader.unpack(">I", first + 4)[0]
            elif kind == b"moof":
                facts.append(["Stored in fragments", "yes"]) if not any(
                    f[0] == "Stored in fragments" for f in facts) else None
            elif kind in (b"\xa9too", b"\xa9swr") and first + 4 < end:
                software.append(_text(bytes(data[first + 4:end])))
        except (struct.error, IndexError):
            reader.complete = False
    # The usual writers keep their name one level deeper, as moov/udta/meta/ilst/(c)too/data.
    software += _tool(reader, data)
    videos = [t for t in tracks.values() if t.get("kind") == "vide"]
    video = videos[0] if videos else {}
    width, height = video.get("size", (0, 0))
    facts += last + [
        ["Video codec", video.get("codec", NOT_STATED)],
        ["Picture size", f"{width} x {height}" if width and height else NOT_STATED],
        ["Tracks", ", ".join(_track(t) for t in tracks.values()) or NOT_STATED],
        ["Writing software", ", ".join(dict.fromkeys(s for s in software if s)) or NOT_STATED],
        ["Entries in the edit list", str(video.get("edits", 0))]]
    return {"facts": facts, "frames": video.get("frames") or None, "empty": None,
            "complete": reader.complete}


def _track(track):
    names = {"vide": "video", "soun": "sound", "text": "text", "tmcd": "time code", "meta": "data"}
    return names.get(track.get("kind"), "other") + (
        f" ({track['length']})" if "length" in track else "")


def _tool(reader, data):
    """The writing software of files made by ffmpeg and others, and nothing else from there."""
    def down(start, end, names):
        for kind, first, last in reader.atoms(start, end):
            if kind == names[0]:
                if len(names) == 1:
                    return [_text(bytes(data[first + 8:last]))]
                return down(first + (4 if kind == b"meta" else 0), last, names[1:])
        return []

    before = reader.complete
    found = down(0, len(data), (b"moov", b"udta", b"meta", b"ilst", b"\xa9too", b"data"))
    reader.complete = before  # QuickTime writes meta differently, and that is not a fault
    return found


def _avi(data):
    facts = {"Made, as the file says": NOT_STATED, "Video codec": NOT_STATED,
             "Picture size": NOT_STATED, "Frames per second, as the file says": NOT_STATED,
             "Writing software": NOT_STATED}
    frames, empty, count, complete, kinds = None, 0, 0, True, []
    waiting = [(12, min(len(data), struct.unpack_from("<I", data, 4)[0] + 8))]
    if waiting[0][1] < struct.unpack_from("<I", data, 4)[0] + 8:
        complete = False
    while waiting:
        start, end = waiting.pop(0)
        while start + 8 <= end:
            tag, size = struct.unpack_from("<4sI", data, start)
            first, last = start + 8, start + 8 + size
            count += 1
            if last > end or count > MAX_ATOMS * 10:
                complete = False
                break
            try:
                if tag == b"LIST":
                    waiting.append((first + 4, last))
                elif tag == b"strh":
                    kinds.append(_text(bytes(data[first:first + 4])))
                    if kinds[-1] == "vids" and frames is None:
                        scale, rate, _, frames = struct.unpack_from("<4I", data, first + 20)
                        if scale and rate:
                            facts["Frames per second, as the file says"] = f"{rate / scale:g}"
                elif tag == b"strf" and kinds and kinds[-1] == "vids":
                    width, height, _, _, codec = struct.unpack_from("<iiHH4s", data, first + 4)
                    facts["Picture size"] = f"{width} x {abs(height)}"
                    facts["Video codec"] = _text(codec) or "uncompressed"
                elif tag == b"ISFT":
                    facts["Writing software"] = _text(bytes(data[first:last])) or NOT_STATED
                elif tag == b"IDIT":
                    facts["Made, as the file says"] = _text(bytes(data[first:last])) or NOT_STATED
                elif tag[2:] in (b"db", b"dc") and not size:
                    empty += 1
            except struct.error:
                complete = False
            start = last + size % 2
    names = {"vids": "video", "auds": "sound", "txts": "text"}
    facts["Tracks"] = ", ".join(names.get(k, "other") for k in kinds) or NOT_STATED
    return {"facts": [list(f) for f in facts.items()], "frames": frames or None, "empty": empty,
            "complete": complete}
