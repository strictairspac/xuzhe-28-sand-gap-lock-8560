from sqlalchemy import Engine

from .inputs import Payload
from .probe import run
from .protocols import handoff
from .sandbox import ticket_table


def replay(db: Engine, left: int, right: int, late: int, protocols):
    """Rehearse the lock protocols between two stored anchors without touching the ledger."""
    with ticket_table(db, left, right) as table:
        results = [run(db, table, item, left, right, late) for item in protocols]
    return results, handoff(results)


def compute(payload: Payload, db: Engine):
    left, right, late = payload.left_ticket, payload.right_ticket, payload.late_ticket
    results, advice = replay(db, left, right, late, payload.protocols)
    return {"late_ticket": late, "replays": results, "handoff": advice}
