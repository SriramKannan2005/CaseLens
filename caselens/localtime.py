"""Show UTC times in a case's time zone. Storage and every rule stay in UTC."""

from zoneinfo import ZoneInfo

UTC = "UTC"


def local(value, zone=UTC):
    """One time as text, without the zone: the column or line that holds it names it."""
    if value is None:
        return "time unknown"
    return f"{value.astimezone(ZoneInfo(zone)):%Y-%m-%d %H:%M:%S}"


def _offset(value):
    text = f"{value:%z}"
    return f"(UTC{text[:3]}:{text[3:5]})"


def span(start, end, zone=UTC):
    """A range as text with the zone named. UTC offsets disambiguate clock changes."""
    first, last = start.astimezone(ZoneInfo(zone)), end.astimezone(ZoneInfo(zone))
    until = f"{last:%H:%M:%S}" if last.date() == first.date() else f"{last:%Y-%m-%d %H:%M:%S}"
    since = f"{first:%Y-%m-%d %H:%M:%S}"
    if zone == UTC:
        return f"{since} to {until} {UTC}"
    if first.utcoffset() == last.utcoffset():
        return f"{since} to {until} {zone} {_offset(first)}"
    return f"{since} {_offset(first)} to {until} {_offset(last)} {zone}"
