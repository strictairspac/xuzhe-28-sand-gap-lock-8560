from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


PROTOCOLS = Literal["rr_range", "rc_range", "rr_point"]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    left_ticket: int = Field(ge=1, le=999_900)
    right_ticket: int = Field(ge=2, le=999_950)
    late_ticket: int = Field(ge=2, le=999_949)
    protocols: list[PROTOCOLS] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def a_late_ticket_in_the_gap(self):
        if not self.left_ticket < self.late_ticket < self.right_ticket:
            raise ValueError("补录票号必须在两张已存票之间")
        if len(self.protocols) != len(set(self.protocols)):
            raise ValueError("同一锁协议只演练一次")
        return self
