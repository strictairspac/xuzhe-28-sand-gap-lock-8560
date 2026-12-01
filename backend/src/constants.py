from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class Status(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Action(StrEnum):
    NEW_INPUT = "input.created"
    QUEUE = "run.queued"
    COMPLETE = "run.finished"
    TICKET_REHEARSED = "ticket.rehearsed"
    TICKET_PLACED = "ticket.placed"


class PlacementState(StrEnum):
    PLACED = "placed"
    REPLAYED = "replayed"
    ALREADY_PLACED = "already_placed"


WRITERS = frozenset({Role.ADMIN, Role.OPERATOR})
LEASE_MS = 60_000
MAX_ATTEMPTS = 3
