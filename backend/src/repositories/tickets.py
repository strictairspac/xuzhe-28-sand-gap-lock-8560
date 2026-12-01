from sqlalchemy import func, select, text

from src.constants import Action
from src.encoding import new_id, now_ms
from src.models import ledger_gate, placements, rehearsals, tickets
from src.repositories.audit import record


def ensure_gate(connection) -> None:
    """Install the singleton placement gate row once, idempotently."""
    if connection.execute(select(ledger_gate.c.id).where(ledger_gate.c.id == 1)).first() is None:
        connection.execute(ledger_gate.insert().values(id=1))


def ledger_ticket(connection, ticket: int):
    query = select(tickets).where(tickets.c.ticket == ticket)
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def nearest_anchors(connection, ticket: int):
    left = connection.execute(
        select(func.max(tickets.c.ticket)).where(tickets.c.ticket < ticket)
    ).scalar()
    right = connection.execute(
        select(func.min(tickets.c.ticket)).where(tickets.c.ticket > ticket)
    ).scalar()
    return left, right


def lock_gate(connection) -> None:
    """Take the ledger-wide placement gate.

    Confirmations serialize on this single row for the short re-check-and-insert
    critical section. Rehearsals never touch it, so practice stays read-only and
    concurrent. Raising when the row is absent prevents an unlocked critical
    section from silently allowing a double placement.
    """
    locked = connection.execute(
        text("SELECT id FROM ledger_gate WHERE id = 1 FOR UPDATE")
    ).first()
    if locked is None:
        raise RuntimeError("placement gate missing; ensure_gate must run before placement")


def nearest_anchors_locked(connection, ticket: int):
    """Current-read (locking) variant of nearest_anchors.

    Runs after the gate is granted; as a locking read it bypasses the RR snapshot
    and observes tickets committed by the placement that held the gate just before.
    """
    left = connection.execute(
        text("SELECT ticket FROM ledger_tickets WHERE ticket < :t "
             "ORDER BY ticket DESC LIMIT 1 FOR UPDATE"),
        {"t": ticket},
    ).scalar()
    right = connection.execute(
        text("SELECT ticket FROM ledger_tickets WHERE ticket > :t "
             "ORDER BY ticket ASC LIMIT 1 FOR UPDATE"),
        {"t": ticket},
    ).scalar()
    return left, right


def ledger_ticket_locked(connection, ticket: int):
    """Current-read of the target ticket; an absent row takes a gap lock (RR)."""
    query = select(tickets).where(tickets.c.ticket == ticket).with_for_update()
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def insert_rehearsal(connection, actor, ticket, left, right, protocols, replays, handoff):
    row = {
        "id": new_id(), "actor": actor, "ticket": ticket,
        "left_anchor": left, "right_anchor": right,
        "protocols": protocols, "replays": replays, "handoff": handoff,
        "created_at_ms": now_ms(),
    }
    connection.execute(rehearsals.insert().values(**row))
    record(connection, actor, Action.TICKET_REHEARSED, row["id"])
    return row


def get_rehearsal(connection, rehearsal_id: str):
    query = select(rehearsals).where(rehearsals.c.id == rehearsal_id)
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def placement_by_request(connection, request_key: str):
    query = select(placements).where(placements.c.request_key == request_key)
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def placement_by_request_locked(connection, request_key: str):
    query = select(placements).where(
        placements.c.request_key == request_key
    ).with_for_update()
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def placement_by_ticket_locked(connection, ticket: int):
    query = select(placements).where(placements.c.ticket == ticket).order_by(
        placements.c.created_at_ms
    ).with_for_update()
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def insert_placement(connection, actor, request_key, request_digest, rehearsal, receipt):
    connection.execute(tickets.insert().values(
        ticket=rehearsal["ticket"], placed_by=actor, placed_at_ms=receipt["placed_at_ms"],
    ))
    connection.execute(placements.insert().values(
        id=receipt["placement_id"], request_key=request_key, request_digest=request_digest,
        rehearsal_id=rehearsal["id"], actor=actor, ticket=rehearsal["ticket"],
        left_anchor=rehearsal["left_anchor"], right_anchor=rehearsal["right_anchor"],
        receipt=receipt, created_at_ms=receipt["placed_at_ms"],
    ))
    record(connection, actor, Action.TICKET_PLACED, receipt["placement_id"])


def read_entry(connection, ticket: int):
    query = select(
        tickets.c.ticket, tickets.c.placed_by, tickets.c.placed_at_ms,
        placements.c.id.label("placement_id"), placements.c.rehearsal_id,
        placements.c.receipt,
    ).select_from(
        tickets.outerjoin(placements, tickets.c.ticket == placements.c.ticket)
    ).where(tickets.c.ticket == ticket)
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def list_entries(connection, limit: int, offset: int):
    query = select(
        tickets.c.ticket, tickets.c.placed_by, tickets.c.placed_at_ms,
        placements.c.id.label("placement_id"), placements.c.rehearsal_id,
        placements.c.receipt,
    ).select_from(
        tickets.outerjoin(placements, tickets.c.ticket == placements.c.ticket)
    ).order_by(tickets.c.ticket).limit(limit).offset(offset)
    return [dict(row) for row in connection.execute(query).mappings()]
