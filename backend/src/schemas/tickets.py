from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.inputs import PROTOCOLS


class RehearsalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    late_ticket: int = Field(ge=2, le=999_949)
    protocols: list[PROTOCOLS] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def one_replay_per_protocol(self):
        if len(self.protocols) != len(set(self.protocols)):
            raise ValueError("同一锁协议只演练一次")
        return self


class PlacementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rehearsal_id: UUID
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")
    confirm: bool
