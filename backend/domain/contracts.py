"""Typed seat, roster and room inspection inputs."""
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Key = Annotated[str, Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]+$")]


class CardStatus(StrEnum):
    EXPECTED = "expected"
    MISSING = "missing_from_floor"
    WRONG_HALL = "wrong_hall"
    WRONG_TABLE = "wrong_table"
    WRONG_SEAT = "wrong_seat"
    UNASSIGNED = "unassigned"
    STORED = "stored"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class GuestPlace(Input):
    guest_code: Key
    placard_text: str = Field(min_length=4, max_length=240)
    hall: Key
    seat: Key
    # 桌的稳定编码；table / table_name 作为兼容别名，允许用桌号或桌名指代。
    table_code: Key | None = None
    table: Key | None = None
    table_name: str | None = Field(default=None, min_length=1, max_length=120)

    def table_ref(self) -> str | None:
        return self.table_code or self.table or self.table_name


class EditionInput(Input):
    previous_edition: int = Field(ge=0)
    source_ref: Key
    places: list[GuestPlace] = Field(min_length=2, max_length=120)


class PlacardInput(Input):
    code: Key
    # 客人宴牌必须给 guest_code；桌牌走 kind='table' 并给 hall/table。
    guest_code: Key | None = None
    kind: str = Field(default="guest", pattern=r"^(guest|table)$")
    hall: Key | None = None
    table: Key | None = None
    table_code: Key | None = None
    table_name: str | None = Field(default=None, min_length=1, max_length=120)

    def table_ref(self) -> str | None:
        return self.table_code or self.table or self.table_name

    @model_validator(mode="after")
    def kind_fields(self):
        if self.kind == "guest" and not self.guest_code:
            raise ValueError("Guest placard requires guest_code")
        if self.kind == "table" and (not self.hall or not self.table_ref()):
            raise ValueError("Table placard requires hall and table")
        return self


class SightingInput(Input):
    witness_ref: Key
    observed_hall: Key | None = None
    observed_seat: Key | None = None
    observed_table: Key | None = None
    observed_table_name: str | None = Field(default=None, min_length=1, max_length=120)

    def table_ref(self) -> str | None:
        return self.observed_table or self.observed_table_name

    @model_validator(mode="after")
    def location_complete(self):
        if self.observed_hall is None and self.observed_seat is not None:
            raise ValueError("Sightings require both hall and seat, or both empty for storage")
        if self.observed_hall is not None and self.observed_seat is None and not self.table_ref():
            raise ValueError(
                "Table-level sighting requires observed_table; seat-level sighting requires observed_seat"
            )
        if self.observed_hall is None and self.table_ref() is not None:
            raise ValueError("Table location requires observed_hall")
        return self


class SweepInput(Input):
    edition: int = Field(gt=0)
    sheet_ref: Key


class OpenInput(Input):
    edition: int = Field(gt=0)
    release_ref: Key


class TableLayoutInput(Input):
    """Register the repeated (hall, table, seat) layout of an on-duty floor."""

    hall: Key
    table: Key
    table_name: str | None = Field(default=None, min_length=1, max_length=120)
    seats: list[Key] = Field(min_length=1, max_length=80)


class TablePlacardInput(Input):
    """Register the one table sign (桌牌) belonging to a hall/table."""

    code: Key
    hall: Key
    table: Key
    table_code: Key | None = None
    table_name: str | None = Field(default=None, min_length=1, max_length=120)
    placard_text: str | None = Field(default=None, min_length=2, max_length=240)

    def table_ref(self) -> str:
        return self.table_code or self.table or (self.table_name or self.table)


class TableOpeningInput(Input):
    """Sign one table open against the current roster edition and live placement."""

    edition: int | None = Field(default=None, gt=0)
    order_ref: Key | None = None
    opening_ref: Key | None = None
    release_ref: Key | None = None
    ref: Key | None = None
    # 仅用于 /banquets/{code}/tables/{table}/opening 这类厅在查询串/体内的别名路径；
    # 厅桌主路径以路径参数为准。
    hall: Key | None = None

    def order_reference(self) -> str | None:
        return self.order_ref or self.opening_ref or self.release_ref or self.ref


class TableOpeningCreateInput(TableOpeningInput):
    """Collection-style create: hall and table live in the request body."""

    hall: Key
    table: Key
