"""Times are stored in UTC and shown in the case's declared time zone."""

from datetime import datetime, timezone

from caselens.clock import Event
from caselens.contradictions import classify, format_finding
from caselens.localtime import local, span


def utc(*parts):
    return datetime(2027, 1, 4, *parts, tzinfo=timezone.utc)


def test_a_time_is_converted():
    assert local(utc(3, 30), "Asia/Kolkata") == "2027-01-04 09:00:00"
    assert local(None, "Asia/Kolkata") == "time unknown"


def test_a_range_names_the_zone_and_its_offset():
    assert span(utc(3, 30), utc(3, 35), "Asia/Kolkata") == (
        "2027-01-04 09:00:00 to 09:05:00 Asia/Kolkata (UTC+05:30)")
    assert span(utc(3, 30), utc(3, 35), "UTC") == "2027-01-04 03:30:00 to 03:35:00 UTC"


def test_a_range_that_ends_on_another_local_day_shows_both_dates():
    assert span(utc(18, 0), utc(19, 0), "Asia/Kolkata") == (
        "2027-01-04 23:30:00 to 2027-01-05 00:30:00 Asia/Kolkata (UTC+05:30)")


def test_a_range_across_a_clock_change_shows_both_offsets():
    start = datetime(2027, 10, 31, 0, 30, tzinfo=timezone.utc)  # London, before
    end = datetime(2027, 10, 31, 1, 30, tzinfo=timezone.utc)  # and after
    assert span(start, end, "Europe/London") == (
        "2027-10-31 01:30:00 (UTC+01:00) to 01:30:00 (UTC+00:00) Europe/London")


def test_a_finding_shows_both_records_in_the_case_zone():
    a = Event("a.csv", 1, "m", "d", "P1", "Library", utc(3, 30), utc(3, 30), "within")
    b = Event("b.csv", 2, "m", "d", "P1", "Hostel", utc(3, 31), utc(3, 31), "within")
    finding = classify(a, b, {frozenset(("Library", "Hostel")): 600})
    assert "09:00:00 to 09:00:00 Asia/Kolkata" in format_finding(finding, "Asia/Kolkata")
    assert "03:30:00 to 03:30:00 UTC" in format_finding(finding)
