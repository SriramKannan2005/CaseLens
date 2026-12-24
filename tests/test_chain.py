"""The canonical form and hash of an entry. No database needed."""

import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from caselens.custody import GENESIS, canonical, entry_hash

FIELDS = dict(
    case_id="c1", sequence=1,
    timestamp=datetime(2027, 1, 4, 9, 30, tzinfo=timezone.utc),
    actor="analyst", action="INGEST", file_path="logs/a.csv",
    file_hash="ab" * 32, previous_entry_hash=GENESIS)

# Written out by hand: changing this form breaks every chain already stored.
EXPECTED = ('["c1",1,"2027-01-04T09:30:00.000000Z","analyst","INGEST","logs/a.csv","'
            + "ab" * 32 + '","' + "0" * 64 + '"]').encode("utf-8")


def test_canonical_form_has_fixed_order_and_utc_microseconds():
    assert canonical(**FIELDS) == EXPECTED
    assert entry_hash(**FIELDS) == hashlib.sha256(EXPECTED).hexdigest()


def test_same_instant_in_another_zone_hashes_the_same():
    ist = timezone(timedelta(hours=5, minutes=30))
    moved = dict(FIELDS, timestamp=datetime(2027, 1, 4, 15, 0, tzinfo=ist))
    assert canonical(**moved) == EXPECTED


def test_a_time_without_a_zone_is_refused():
    with pytest.raises(ValueError):
        canonical(**dict(FIELDS, timestamp=datetime(2027, 1, 4, 9, 30)))


@pytest.mark.parametrize("name, other", [
    ("case_id", "c2"), ("sequence", 2), ("actor", "x"), ("action", "x"),
    ("file_path", None), ("file_hash", None), ("previous_entry_hash", "1" * 64),
    ("timestamp", datetime(2027, 1, 4, 9, 30, 0, 1, tzinfo=timezone.utc)),
])
def test_every_field_changes_the_hash(name, other):
    assert entry_hash(**dict(FIELDS, **{name: other})) != entry_hash(**FIELDS)


def test_empty_text_and_missing_value_hash_differently():
    assert entry_hash(**dict(FIELDS, file_path="")) != entry_hash(**dict(FIELDS, file_path=None))
