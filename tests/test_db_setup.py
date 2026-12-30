from datetime import datetime

import mysql.connector
import pytest

ACCESS_DENIED = 1142
CHECK_FAILED = 3819
DUPLICATE = 1062


def run(conn, sql, params=()):
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall() if cursor.description else None


def refused(conn, sql, errno):
    with pytest.raises(mysql.connector.Error) as error:
        run(conn, sql)
    assert error.value.errno == errno


@pytest.mark.parametrize("sql", [
    "UPDATE custody_log SET actor = 'x' WHERE 1 = 0",
    "DELETE FROM custody_log WHERE 1 = 0",
])
@pytest.mark.parametrize("database", ["database", "test_database"])
def test_app_user_cannot_change_the_custody_log(app_db, settings, database, sql):
    run(app_db, f"USE `{getattr(settings, database)}`")
    refused(app_db, sql, ACCESS_DENIED)


def test_app_user_is_granted_only_select_and_insert(app_db, settings):
    grants = [row[0] for row in run(app_db, "SHOW GRANTS")]
    table_grants = [g for g in grants if not g.startswith("GRANT USAGE")]
    names = [settings.database, settings.test_database]
    if any("`caselens_demo`" in g for g in table_grants):  # only once setup_demo.sql was run
        names.append("caselens_demo")
    assert sorted(table_grants) == sorted(
        f"GRANT SELECT, INSERT ON `{name}`.`{table}` TO `{settings.user}`@`localhost`"
        for name in names for table in ("event", "custody_log"))


def test_tamper_user_has_nothing_outside_the_test_custody_log(tamper_db, settings):
    grants = [row[0] for row in run(tamper_db, "SHOW GRANTS")]
    table_grants = [g for g in grants if not g.startswith("GRANT USAGE")]
    assert table_grants == [
        f"GRANT SELECT, UPDATE, DELETE ON `{settings.test_database}`.`custody_log` "
        f"TO `{settings.tamper_user}`@`localhost`"]
    refused(tamper_db, f"SELECT * FROM `{settings.database}`.custody_log", ACCESS_DENIED)


def insert_event(conn, case_id, start, end):
    run(conn, "INSERT INTO `event` (case_id, source_file, source_line, module,"
              " description, subject, location, start_time, end_time)"
              " VALUES (%s, 'a.csv', 2, 'm', 'd', 'P1', 'Library', %s, %s)",
        (case_id, start, end))


@pytest.mark.parametrize("kind", ["within", "throughout", None])
def test_event_stores_its_time_kind_and_an_unknown_place(app_db, case_id, kind):
    run(app_db, "INSERT INTO `event` (case_id, source_file, source_line, module,"
                " description, subject, location, time_kind)"
                " VALUES (%s, 'a.csv', 2, 'm', 'd', 'P1', NULL, %s)", (case_id, kind))
    assert run(app_db, "SELECT location, time_kind FROM `event` WHERE case_id = %s",
               (case_id,)) == [(None, kind)]


def test_event_refuses_another_time_kind(app_db, case_id):
    with pytest.raises(mysql.connector.Error) as error:
        run(app_db, "INSERT INTO `event` (case_id, source_file, source_line, module,"
                    " description, subject, time_kind)"
                    " VALUES (%s, 'a.csv', 2, 'm', 'd', 'P1', 'mostly')", (case_id,))
    assert error.value.errno == CHECK_FAILED


def test_one_source_line_is_stored_once_per_case(app_db, case_id):
    insert_event(app_db, case_id, None, None)
    with pytest.raises(mysql.connector.Error) as error:
        insert_event(app_db, case_id, None, None)
    assert error.value.errno == DUPLICATE


def test_event_keeps_microseconds(app_db, case_id):
    start = datetime(2027, 1, 4, 9, 0, 0, 123456)
    insert_event(app_db, case_id, start, start)
    assert run(app_db, "SELECT start_time, end_time FROM `event` WHERE case_id = %s",
               (case_id,)) == [(start, start)]


def test_event_time_can_be_unknown(app_db, case_id):
    insert_event(app_db, case_id, None, None)
    assert run(app_db, "SELECT start_time, end_time FROM `event` WHERE case_id = %s",
               (case_id,)) == [(None, None)]


@pytest.mark.parametrize("start, end", [
    (datetime(2027, 1, 4, 9), None),
    (None, datetime(2027, 1, 4, 9)),
    (datetime(2027, 1, 4, 10), datetime(2027, 1, 4, 9)),
])
def test_event_rejects_half_known_or_backwards_times(app_db, case_id, start, end):
    with pytest.raises(mysql.connector.Error) as error:
        insert_event(app_db, case_id, start, end)
    assert error.value.errno == CHECK_FAILED
