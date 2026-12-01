from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from .protocols import ISOLATION, lock_existing


def run(db, table, protocol, left, right, ticket):
    isolation = ISOLATION[protocol]
    with db.connect().execution_options(isolation_level=isolation) as first, db.connect() as second:
        with first.begin() as transaction:
            locked = lock_existing(first, table, protocol, left, right)
            first_id = first.exec_driver_sql("SELECT CONNECTION_ID()").scalar_one()
            second_id = second.exec_driver_sql("SELECT CONNECTION_ID()").scalar_one()
            assert first_id != second_id
            previous_timeout = second.exec_driver_sql("SELECT @@SESSION.innodb_lock_wait_timeout").scalar_one()
            second.exec_driver_sql("SET SESSION innodb_lock_wait_timeout = 1")
            code = None
            try:
                second.execute(text(f"INSERT INTO {table} (ticket) VALUES (:ticket)"), {"ticket": ticket})
            except OperationalError as exc:
                code = exc.orig.args[0]
                if code != 1205:
                    raise
            finally:
                second.rollback()
                second.execute(text("SET SESSION innodb_lock_wait_timeout = :timeout"), {"timeout": previous_timeout})
                second.commit()
            transaction.rollback()
    return {"protocol": protocol, "isolation": isolation, "locked_tickets": locked,
            "outcome": "lock_timeout" if code is not None else "insert_allowed", "mysql_code": code}
