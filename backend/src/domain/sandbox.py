from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy import text


@contextmanager
def ticket_table(db, left, right):
    name = "ticket_demo_" + uuid4().hex
    with db.begin() as conn:
        conn.exec_driver_sql(f"CREATE TABLE {name} (ticket integer NOT NULL PRIMARY KEY) ENGINE=InnoDB")
    try:
        with db.begin() as conn:
            conn.execute(text(f"INSERT INTO {name} (ticket) VALUES (:ticket)"), [
                {"ticket": number} for number in (left - 1, left, right, right + 1)
            ])
        yield name
    finally:
        with db.begin() as conn:
            conn.exec_driver_sql(f"DROP TABLE {name}")
