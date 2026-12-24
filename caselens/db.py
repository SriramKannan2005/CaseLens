import mysql.connector


def connect(settings, database=None, user=None, password=None):
    """Connect as the app user unless another user is given.

    autocommit is on so every read sees what is in the database now,
    including changes made by someone else.
    """
    return mysql.connector.connect(
        host=settings.host,
        port=settings.port,
        database=database or settings.database,
        user=user or settings.user,
        password=password or settings.password,
        charset="utf8mb4",
        autocommit=True,
    )
