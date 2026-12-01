from sqlalchemy import text


ISOLATION = {"rr_range": "REPEATABLE READ", "rc_range": "READ COMMITTED", "rr_point": "REPEATABLE READ"}


def lock_existing(connection, table, protocol, left, right):
    predicate = "ticket = :left" if protocol == "rr_point" else "ticket BETWEEN :left AND :right"
    command = text(
        f"SELECT ticket FROM {table} FORCE INDEX (PRIMARY) WHERE {predicate} ORDER BY ticket FOR UPDATE"
    )
    return list(connection.execute(command, {"left": left, "right": right}).scalars())


def handoff(results):
    if not any(row["outcome"] == "lock_timeout" for row in results):
        return "no_timeout_observed"
    if any(row["protocol"] == "rr_point" and row["outcome"] == "insert_allowed" for row in results):
        return "lock_existing_ticket_when_range_reservation_is_not_required"
    return "wait_for_range_transaction_to_end"
