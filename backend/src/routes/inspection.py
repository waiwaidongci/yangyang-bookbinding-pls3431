from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.cache import write_allowed
from src.domain import inspection
from src.domain.contract import CARD_RESOURCE, INSPECTION_RESOURCE
from src.enums import InspectionState, Role
from src.errors import Problem
from src.schemas.inspection import (
    BoardDecision, BoardDetail, BoardItem, BoardOpen, CardInput, CardItem, LateRecordInput,
    ResultInput, RunCards,
)
from src.security import current_user, require
from src.services import inspection as boards


router = APIRouter(tags=["Quick inspection"])
WRITER = [Depends(require(Role.ANALYST))]


def _limit(actor: str) -> None:
    if not write_allowed(f"inspection:{actor}", 60):
        raise Problem(429, "inspection_limited", "Inspection quota reached.")


@router.get(f"/{INSPECTION_RESOURCE}", response_model=list[BoardItem])
def list_boards(
    state: InspectionState | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return boards.list_boards(state, limit, offset)


@router.post(f"/{INSPECTION_RESOURCE}", response_model=BoardDecision, status_code=201)
def open_board(data: BoardOpen, user=Depends(require(Role.ANALYST))):
    """Register a board with the levels already measured and read back the next item."""
    _limit(user["id"])
    return boards.open_board(data, user["id"])


@router.get(f"/{INSPECTION_RESOURCE}/{{board_no}}", response_model=BoardDetail)
def read_board(board_no: str, _user=Depends(current_user)):
    """Read back the next item or disposition of one board by its board number."""
    return boards.detail(board_no)


@router.post(f"/{INSPECTION_RESOURCE}/{{board_no}}/claim", response_model=BoardDecision)
def claim(board_no: str, user=Depends(require(Role.ANALYST))):
    """Claim the issued work order; its test is used from now on."""
    _limit(user["id"])
    return boards.claim_order(board_no, user["id"])


@router.post(f"/{INSPECTION_RESOURCE}/{{board_no}}/result", response_model=BoardDecision)
def result(board_no: str, data: ResultInput, user=Depends(require(Role.ANALYST))):
    """Return the ordered item's value and continue with the tests that remain."""
    _limit(user["id"])
    return boards.record_result(board_no, data.item, data.value, user["id"])


@router.get(f"/{CARD_RESOURCE}", response_model=list[CardItem])
def list_cards(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return boards.list_cards(limit, offset)


@router.post(f"/{CARD_RESOURCE}", response_model=CardItem, status_code=201)
def add_card(data: CardInput, user=Depends(require(Role.ANALYST))):
    """Append one reference card."""
    _limit(user["id"])
    return boards.add_card(user["id"], {"pattern": data.pattern, "verdict": data.verdict.value})


@router.post(f"/{CARD_RESOURCE}/late-record", response_model=CardItem, status_code=201)
def late_record(data: LateRecordInput, user=Depends(require(Role.ANALYST))):
    """Book a late-arriving coupon record; it joins the cards in booking order."""
    _limit(user["id"])
    try:
        card_pattern = inspection.pattern(data.measured)
    except ValueError as error:
        raise Problem(422, "invalid_reference_record", str(error)) from None
    ruling = "retest" if data.retest else "no_retest"
    return boards.add_card(user["id"], {"pattern": card_pattern, "verdict": ruling})


@router.post("/runs/{run_id}/reference-cards", response_model=RunCards, status_code=201)
def book_run_cards(run_id: UUID, user=Depends(require(Role.REVIEWER))):
    """Book one reference card per record of an approved run; repeating is harmless."""
    _limit(user["id"])
    return boards.book_run_cards(run_id, user["id"])


@router.get("/runs/{run_id}/reference-cards", response_model=RunCards)
def run_cards(run_id: UUID, _user=Depends(current_user)):
    return boards.run_cards(run_id)