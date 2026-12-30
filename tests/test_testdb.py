"""The test database is emptied only when the server itself says that it is caselens_test."""

import pytest
import testdb

from caselens import cases
from caselens.custody import CustodyLog
from caselens.db import connect


class Elsewhere:
    """A connection whose server answers with another database."""

    def __init__(self, name):
        self.name, self.asked = name, []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def execute(self, sql, params=()):
        self.asked.append(sql)

    def fetchone(self):
        return (self.name,)


@pytest.mark.parametrize("name", ["caselens", "caselens_demo", "CASELENS_TEST", "", None])
def test_any_other_database_is_refused_before_anything_is_deleted(name):
    conn = Elsewhere(name)
    for act in (testdb.empty, lambda c: testdb.remove(c, ["a"])):
        with pytest.raises(SystemExit, match="caselens_test"):
            act(conn)
    assert not any("DELETE" in sql for sql in conn.asked)


def test_only_the_named_cases_are_removed(app_db, tamper_db, tmp_path, case_id):
    for name in (case_id, case_id + "-kept"):
        CustodyLog(app_db, name, tmp_path).append("tester", "NOTE")
    testdb.remove(tamper_db, [case_id])
    left = [CustodyLog(app_db, n, tmp_path / "other").inspect()[0]
            for n in (case_id, case_id + "-kept")]
    assert not left[0] and len(left[1]) == 1


def test_only_cases_that_were_written_to_are_noted(app_db, tmp_path, case_id):
    """The home screen opens the cases of tests that run beside this one. They are not ours."""
    made = set()
    with testdb.noting(made):
        CustodyLog(app_db, case_id, tmp_path).append("tester", "NOTE")
        CustodyLog(app_db, case_id + "-other", tmp_path).inspect()
    CustodyLog(app_db, case_id + "-after", tmp_path).append("tester", "NOTE")
    assert made == {case_id}


def test_the_home_screen_lists_only_the_cases_of_this_run(app_db, tmp_path, case_id):
    CustodyLog(app_db, case_id, tmp_path).append("tester", "NOTE")
    with app_db.cursor() as cursor:  # as another run would, so it is not noted
        cursor.execute("INSERT INTO custody_log SELECT CONCAT(case_id, '-beside'), `sequence`,"
                       " `timestamp`, actor, `action`, file_path, file_hash, previous_entry_hash,"
                       " entry_hash FROM custody_log WHERE case_id = %s", (case_id,))
    try:
        listed = [name for name, _ in cases.known_cases(app_db)]
        assert case_id in listed and case_id + "-beside" not in listed
    finally:
        testdb.OURS.add(case_id + "-beside")


def test_the_settings_name_the_same_database(settings):
    conn = connect(settings, settings.test_database)
    try:
        assert testdb.name_of(conn) == "caselens_test"
    finally:
        conn.close()
