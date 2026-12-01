from fastapi import APIRouter, Depends, HTTPException, Query, Response

from src.constants import PlacementState
from src.database import engine
from src.repositories import tickets as ledger
from src.schemas.tickets import PlacementCreate, RehearsalCreate
from src.security.access import Actor, actor, can_write
from src.services.tickets import LedgerRejected, place, rehearse


router = APIRouter(prefix="/api/tickets", tags=["tickets"])


def refused(error: LedgerRejected) -> HTTPException:
    return HTTPException(error.status, {"reason": error.reason, "detail": error.detail, **error.extras})


@router.get("", dependencies=[Depends(actor)])
def index(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    with engine.connect() as connection:
        items = ledger.list_entries(connection, limit, offset)
    return {"items": items, "limit": limit, "offset": offset}


@router.get("/{ticket}", dependencies=[Depends(actor)])
def entry(ticket: int):
    if not 1 <= ticket <= 999_950:
        raise HTTPException(422, "票号超出票册范围")
    with engine.connect() as connection:
        row = ledger.read_entry(connection, ticket)
    if row is None:
        raise HTTPException(404, "票号不在票册中")
    return row


@router.post("/rehearsals", status_code=201)
def start_rehearsal(body: RehearsalCreate, current: Actor = Depends(can_write)):
    try:
        return rehearse(current.email, body.late_ticket, body.protocols)
    except LedgerRejected as error:
        raise refused(error) from error


@router.post("/placements", status_code=201)
def confirm_placement(body: PlacementCreate, response: Response, current: Actor = Depends(can_write)):
    try:
        result = place(current.email, str(body.rehearsal_id), body.request_id, body.confirm)
    except LedgerRejected as error:
        raise refused(error) from error
    # A replayed retry or a placement that lost a race did not create a new ticket.
    if result["state"] != PlacementState.PLACED:
        response.status_code = 200
    return result
