from sqlalchemy.exc import IntegrityError

from src.constants import PlacementState
from src.database import engine
from src.domain.engine import replay
from src.encoding import checksum, new_id, now_ms
from src.repositories import tickets as ledger


class LedgerRejected(Exception):
    """A placement could not be committed; carries a stable reason and HTTP status."""

    def __init__(self, reason: str, detail: str, status: int = 409, extras: dict | None = None):
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.status = status
        self.extras = extras or {}


def _receipt(placement_id, ticket, left, right, actor, placed_at_ms):
    return {
        "placement_id": placement_id, "ticket": ticket,
        "left_anchor": left, "right_anchor": right,
        "placed_by": actor, "placed_at_ms": placed_at_ms,
    }


def rehearse(actor: str, late_ticket: int, protocols: list[str]) -> dict:
    """Rehearse the lock protocols between the two nearest stored tickets.

    Never writes the ticket ledger. The rehearsal records the anchors it ran
    against so a later placement can prove the gap has not drifted. The probe runs
    outside any ledger transaction; the record is written afterwards in a short
    transaction that re-checks the target is still missing.
    """
    with engine.connect() as connection:
        if ledger.ledger_ticket(connection, late_ticket) is not None:
            raise LedgerRejected(
                "already_placed", f"票号 {late_ticket} 已在票册中", status=409,
                extras=_anchors(connection, late_ticket),
            )
        left, right = ledger.nearest_anchors(connection, late_ticket)
    if left is None or right is None:
        raise LedgerRejected(
            "no_anchors", f"票号 {late_ticket} 两侧缺少已存票，无法演练", status=409,
            extras={"left_anchor": left, "right_anchor": right},
        )

    replays, handoff = replay(engine, left, right, late_ticket, protocols)

    with engine.begin() as connection:
        if ledger.ledger_ticket(connection, late_ticket) is not None:
            raise LedgerRejected(
                "already_placed", f"票号 {late_ticket} 已在票册中", status=409,
                extras=_anchors(connection, late_ticket),
            )
        row = ledger.insert_rehearsal(
            connection, actor, late_ticket, left, right, protocols, replays, handoff,
        )
    return {
        "rehearsal_id": row["id"], "ticket": late_ticket,
        "left_anchor": left, "right_anchor": right,
        "protocols": protocols, "replays": replays, "handoff": handoff,
    }


def place(actor: str, rehearsal_id: str, request_id: str, confirm: bool) -> dict:
    """Confirm a rehearsal and place the missing ticket exactly once, idempotently."""
    digest = checksum({"rehearsal_id": rehearsal_id, "request_id": request_id, "actor": actor})
    with engine.begin() as connection:
        rehearsal = ledger.get_rehearsal(connection, rehearsal_id)
        if rehearsal is None or rehearsal["actor"] != actor:
            raise LedgerRejected("unknown_rehearsal", "演练记录不存在", status=404)
        if not confirm:
            raise LedgerRejected("confirmation_required", "落票需要 confirm=true", status=409)

        ticket = rehearsal["ticket"]
        # The single gate row serializes the short confirm-and-insert critical
        # section. Every read below runs after the gate is granted, and InnoDB
        # locking reads see the latest committed state, so a rival placement that
        # won the gate just before is visible here.
        ledger.lock_gate(connection)

        prior = _replay_request(connection, actor, request_id, digest, lock=True)
        if prior is not None:
            return prior

        placed = ledger.ledger_ticket_locked(connection, ticket)
        if placed is not None:
            return _already_placed(connection, ticket, actor, request_id, digest)

        left, right = ledger.nearest_anchors_locked(connection, ticket)
        if (left, right) != (rehearsal["left_anchor"], rehearsal["right_anchor"]):
            if left is None or right is None:
                raise LedgerRejected(
                    "no_anchors", "漏票两侧已无成对已存票，请重新演练", status=409,
                    extras={"left_anchor": left, "right_anchor": right},
                )
            raise LedgerRejected(
                "stale_rehearsal", "漏票仍空但邻票已变化，请重新演练后再落票", status=409,
                extras={"left_anchor": left, "right_anchor": right},
            )

        receipt = _receipt(new_id(), ticket, left, right, actor, now_ms())
        try:
            ledger.insert_placement(
                connection, actor, request_id, digest, rehearsal, receipt,
            )
        except IntegrityError as error:
            raise LedgerRejected(
                "already_placed", f"票号 {ticket} 刚被另一班落票", status=409,
            ) from error
        return {"state": PlacementState.PLACED, "receipt": receipt}


def _replay_request(connection, actor, request_id, digest, lock=False):
    prior = (
        ledger.placement_by_request_locked(connection, request_id) if lock
        else ledger.placement_by_request(connection, request_id)
    )
    if prior is None:
        return None
    if prior["actor"] != actor or prior["request_digest"] != digest:
        raise LedgerRejected(
            "request_conflict", "该请求号已用于另一次落票，请换新请求号", status=409,
            extras={"placement_id": prior["id"]},
        )
    return {"state": PlacementState.REPLAYED, "receipt": prior["receipt"]}


def _already_placed(connection, ticket, actor, request_id, digest):
    # A retry of the same request still receives its original receipt. Use a
    # locking (current) read so a retry is recognised even under a stale snapshot.
    replication = _replay_request(connection, actor, request_id, digest, lock=True)
    if replication is not None:
        return replication
    prior = ledger.placement_by_ticket_locked(connection, ticket)
    if prior is None:
        raise LedgerRejected("already_placed", f"票号 {ticket} 已在票册中", status=409)
    return {
        "state": PlacementState.ALREADY_PLACED,
        "receipt": prior["receipt"],
        "owner": prior["actor"],
    }


def _anchors(connection, ticket):
    left, right = ledger.nearest_anchors(connection, ticket)
    return {"left_anchor": left, "right_anchor": right}
