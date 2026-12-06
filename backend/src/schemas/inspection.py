from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.domain import inspection
from src.enums import InspectionState, Ruling


class BoardOpen(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    board_no: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    lot: str | None = Field(None, min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    supplier: str | None = Field(None, min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    measured: dict[str, float] = Field(default_factory=dict)
    tests_allowed: int | None = Field(None, ge=1, le=inspection.MAX_TESTS)

    @field_validator("measured")
    @classmethod
    def known_items(cls, value):
        unknown = set(value) - set(inspection.WINDOWS)
        if unknown:
            raise ValueError(f"Unknown measurements: {', '.join(sorted(unknown))}.")
        return value


class ResultInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    item: str
    value: float

    @field_validator("item")
    @classmethod
    def known_item(cls, value):
        if value not in inspection.WINDOWS:
            raise ValueError("Unknown measurement.")
        return value


class CardInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    pattern: str = Field(min_length=len(inspection.MEASUREMENTS), max_length=len(inspection.MEASUREMENTS),
                         pattern=r"^[01]{6}$")
    verdict: Ruling


class LateRecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    measured: dict[str, float]
    retest: bool

    @field_validator("measured")
    @classmethod
    def all_items(cls, value):
        unknown = set(value) - set(inspection.MEASUREMENTS)
        if unknown:
            raise ValueError(f"Unknown measurements: {', '.join(sorted(unknown))}.")
        return value


class CardItem(BaseModel):
    id: int
    pattern: str
    ruling: Ruling
    source_run: UUID | None
    source_record: str | None
    booking: int


class RunCards(BaseModel):
    run_id: UUID
    cards: list[CardItem]


class BoardDecision(BaseModel):
    board_no: str
    state: InspectionState
    action: str
    next_item: str | None
    disposition: str | None
    reason: str
    remaining: int
    tests_used: int
    tests_allowed: int
    measured_levels: dict[str, int]
    matched_cards: int
    verdict_counts: dict[str, int]
    required_tests: int | None
    open_order: dict | None


class BoardItem(BaseModel):
    board_no: str
    lot: str | None
    supplier: str | None
    state: InspectionState
    disposition: str | None
    tests_used: int
    tests_allowed: int
    updated_at: datetime


class BoardDetail(BaseModel):
    board_no: str
    lot: str | None
    supplier: str | None
    state: InspectionState
    disposition: str | None
    next_item: str | None
    tests_used: int
    tests_allowed: int
    measured_levels: dict[str, int]
    measured_values: dict[str, float]
    decision: dict | None
    open_order: dict | None
    created_at: datetime
    updated_at: datetime
