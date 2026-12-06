"""Reference cards and quick-inspection boards.

Booking order.  Every card booking, board opening, claim and returned result
takes the next value of ``inspection_booking_seq`` while holding the
transaction-scoped advisory lock that guards it.  The lock is released only at
commit, so the value order is the order in which the changes became visible: a
card booked before a claim is part of the cards that claim sees, while a card
booked after a claim cannot change a claim already issued.  Concurrent card
backfills and claims thus proceed in booking order.
"""
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.database import pool
from src.domain import inspection
from src.enums import InspectionState, RunState, Verdict
from src.errors import Problem
from src.models import audit, runs


LOCK = 71929
CARD_COLUMNS = "id, pattern, ruling, source_run, source_record, booking"
BOARD_COLUMNS = ("board_no, lot, supplier, state, disposition, tests_used, tests_allowed, "
                 "measured, measured_values, decision, created_at, updated_at")


def _book(conn):
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
    return conn.execute("SELECT nextval('inspection_booking_seq')").fetchone()["nextval"]


def _board(conn, board_no, lock=False):
    return conn.execute(
        f"SELECT * FROM inspections WHERE board_no=%s{' FOR UPDATE' if lock else ''}", (board_no,),
    ).fetchone()


def _open_order(conn, board_no):
    return conn.execute(
        "SELECT * FROM inspection_orders WHERE board_no=%s AND state IN ('ordered','claimed')",
        (board_no,),
    ).fetchone()


def _order_view(order):
    if order is None:
        return None
    return {"item": order["item"], "state": order["state"], "booking": order["booking"],
            "value": order["value"], "level": order["level"]}


# ---------------------------------------------------------------- reference cards

def _run_cards(conn, run_id):
    return {"run_id": run_id, "cards": conn.execute(
        f"SELECT {CARD_COLUMNS} FROM reference_cards WHERE source_run=%s ORDER BY booking", (run_id,),
    ).fetchall()}


def _review(conn, run_id):
    return conn.execute("SELECT verdict FROM reviews WHERE run_id=%s", (run_id,)).fetchone()


def book_run_cards(run_id, actor_id):
    """Book one reference card per artifact record of an approved run."""
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id, lock=True)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "Reference cards need a successful run.")
        review = _review(conn, run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "release_not_approved", "Reference cards need an approved run.")
        booked = 0
        # Hold the booking lock while the whole run's cards are booked so these
        # cards keep one contiguous place in booking order.
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        for record in run["report"]["artifact"]["records"]:
            card_pattern, ruling = inspection.card_for_record(record)
            booking = conn.execute("SELECT nextval('inspection_booking_seq')").fetchone()["nextval"]
            inserted = conn.execute(
                """INSERT INTO reference_cards(pattern, ruling, source_run, source_record, created_by, booking)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(source_run, source_record) DO NOTHING
                RETURNING id""",
                (card_pattern, ruling, run_id, record["id"], actor_id, booking),
            ).fetchone()
            booked += 1 if inserted else 0
        if booked:
            audit.record(conn, actor_id, "reference_cards.booked", run_id, {"cards": booked})
        return _run_cards(conn, run_id)


def run_cards(run_id):
    with pool.connection() as conn:
        return _run_cards(conn, run_id)


def list_cards(limit, offset):
    with pool.connection() as conn:
        return conn.execute(
            f"SELECT {CARD_COLUMNS} FROM reference_cards ORDER BY booking DESC LIMIT %s OFFSET %s",
            (limit, offset),
        ).fetchall()


def add_card(actor_id, card):
    """Append a late-arriving coupon record to the reference cards."""
    with pool.connection() as conn:
        booking = _book(conn)
        item = conn.execute(
            f"""INSERT INTO reference_cards(pattern, ruling, created_by, booking)
            VALUES (%s,%s,%s,%s) RETURNING {CARD_COLUMNS}""",
            (card["pattern"], card["verdict"], actor_id, booking),
        ).fetchone()
        audit.record(conn, actor_id, "reference_cards.added", item["id"],
                     {"pattern": card["pattern"], "ruling": card["verdict"]})
    return item


# ------------------------------------------------------------------- inspections

def _visible_cards(conn, booking):
    rows = conn.execute("SELECT pattern, ruling FROM reference_cards WHERE booking<=%s",
                        (booking,)).fetchall()
    return [(row["pattern"], row["ruling"]) for row in rows]


def _judge(conn, used, remaining, booking, tests_allowed):
    return inspection.judge({item: int(bit) for item, bit in used.items()}, remaining,
                            _visible_cards(conn, booking), max_tests=tests_allowed)


def _state_for(decided):
    return {inspection.MEASURE: InspectionState.AWAITING_MEASUREMENT,
            inspection.SETTLE: InspectionState.SETTLED}.get(decided["action"],
                                                            InspectionState.FULL_INSPECTION)


def _save(conn, board_no, used, values, tests_used, decided, booking):
    conn.execute(
        """UPDATE inspections SET state=%s, disposition=%s, tests_used=%s, measured=%s,
        measured_values=%s, decision=%s, booking=%s, updated_at=now() WHERE board_no=%s""",
        (_state_for(decided).value, decided["disposition"], tests_used,
         Jsonb(used), Jsonb(values), Jsonb(decided), booking, board_no),
    )
    if decided["action"] == inspection.MEASURE:
        conn.execute(
            "INSERT INTO inspection_orders(board_no, item, state, booking) VALUES (%s,%s,'ordered',%s)",
            (board_no, decided["next_item"], booking),
        )


def _view(board, decided):
    return {**decided, "board_no": board["board_no"], "state": board["state"],
            "tests_used": board["tests_used"], "tests_allowed": board["tests_allowed"]}


def _decision_view(conn, board, decided):
    return {**_view(board, decided), "open_order": _order_view(_open_order(conn, board["board_no"]))}


def open_board(data, actor_id):
    """Register a board with the levels already measured and judge it."""
    try:
        used = inspection.levels(data.measured)
    except ValueError as error:
        raise Problem(422, "invalid_measurement", str(error)) from None
    values = {item: float(value) for item, value in data.measured.items()}
    tests_allowed = data.tests_allowed or inspection.MAX_TESTS
    if len(used) > tests_allowed:
        raise Problem(422, "too_many_measurements",
                      f"A board allows at most {tests_allowed} measurements.")
    with pool.connection() as conn:
        if _board(conn, data.board_no) is not None:
            raise Problem(409, "board_exists", "That board number was already inspected.")
        booking = _book(conn)
        decided = _judge(conn, used, tests_allowed - len(used), booking, tests_allowed)
        conn.execute(
            """INSERT INTO inspections(id, board_no, lot, supplier, state, disposition,
            tests_allowed, booking, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (uuid4(), data.board_no, data.lot, data.supplier, _state_for(decided).value,
             decided["disposition"], tests_allowed, booking, actor_id),
        )
        _save(conn, data.board_no, used, values, len(used), decided, booking)
        audit.record(conn, actor_id, "inspection.opened", data.board_no,
                     {"action": decided["action"], "measured": len(used)})
        board = _board(conn, data.board_no)
        return _decision_view(conn, board, decided)


def claim_order(board_no, actor_id):
    """Claim the open work order; a claimed test occupies one of the board's tests."""
    with pool.connection() as conn:
        board = _board(conn, board_no, lock=True)
        if board is None:
            raise Problem(404, "board_missing", "Board was not inspected yet.")
        if board["state"] != InspectionState.AWAITING_MEASUREMENT:
            raise Problem(409, "inspection_settled", "This board is no longer awaiting a measurement.")
        order = _open_order(conn, board_no)
        if order is None:
            raise Problem(404, "order_missing", "There is no work order to claim.")
        if order["state"] == "claimed":
            raise Problem(409, "order_claimed", "This work order was already claimed.")
        if board["tests_used"] + 1 > board["tests_allowed"]:
            raise Problem(409, "tests_exhausted", "This board has no test left.")
        booking = _book(conn)
        conn.execute("UPDATE inspection_orders SET state='claimed', claimed_at=now() WHERE id=%s",
                     (order["id"],))
        conn.execute("UPDATE inspections SET tests_used=%s, booking=%s, updated_at=now() WHERE board_no=%s",
                     (board["tests_used"] + 1, booking, board_no))
        audit.record(conn, actor_id, "inspection.claimed", board_no,
                     {"item": order["item"], "tests_used": board["tests_used"] + 1})
        stored = _board(conn, board_no)
        # The claimed test now counts as used; only the tests still left may
        # judge the board after the result returns.
        decided = {**stored["decision"],
                   "remaining": stored["tests_allowed"] - stored["tests_used"]}
        return _decision_view(conn, stored, decided)


def record_result(board_no, item, value, actor_id):
    """Return the open work order's measured value and judge the board again."""
    with pool.connection() as conn:
        board = _board(conn, board_no, lock=True)
        if board is None:
            raise Problem(404, "board_missing", "Board was not inspected yet.")
        if board["state"] != InspectionState.AWAITING_MEASUREMENT:
            raise Problem(409, "inspection_settled", "This board is no longer awaiting a measurement.")
        order = _open_order(conn, board_no)
        if order is None or order["item"] != item:
            raise Problem(409, "order_mismatch", "Return the value of the item in the open work order.")
        try:
            bit = inspection.level(item, value)
        except ValueError as error:
            raise Problem(422, "invalid_measurement", str(error)) from None
        booking = _book(conn)
        used = dict(board["measured"])
        values = dict(board["measured_values"])
        used[item] = bit
        values[item] = float(value)
        claimed = order["state"] == "claimed"
        tests_used = board["tests_used"] + (0 if claimed else 1)
        if tests_used > board["tests_allowed"]:
            raise Problem(409, "tests_exhausted", "This board has no test left for that measurement.")
        conn.execute(
            """UPDATE inspection_orders SET state='returned', level=%s, value=%s, returned_at=now()
            WHERE id=%s""", (bit, float(value), order["id"]),
        )
        decided = _judge(conn, used, board["tests_allowed"] - tests_used, booking,
                         board["tests_allowed"])
        _save(conn, board_no, used, values, tests_used, decided, booking)
        audit.record(conn, actor_id, "inspection.measured", board_no,
                     {"item": item, "level": bit, "action": decided["action"]})
        stored = _board(conn, board_no)
        return _decision_view(conn, stored, decided)


def detail(board_no):
    """Read back the next item or the disposition of a board."""
    with pool.connection() as conn:
        board = _board(conn, board_no)
        if board is None:
            raise Problem(404, "board_missing", "Board was not inspected yet.")
        order = _open_order(conn, board_no)
        decided = board["decision"] or {}
        return {
            "board_no": board["board_no"], "lot": board["lot"], "supplier": board["supplier"],
            "state": board["state"], "disposition": board["disposition"],
            "next_item": decided.get("next_item") if order is None else order["item"],
            "tests_used": board["tests_used"], "tests_allowed": board["tests_allowed"],
            "measured_levels": board["measured"], "measured_values": board["measured_values"],
            "decision": board["decision"], "open_order": _order_view(order),
            "created_at": board["created_at"], "updated_at": board["updated_at"],
        }


def list_boards(state, limit, offset):
    with pool.connection() as conn:
        query = f"SELECT {BOARD_COLUMNS} FROM inspections"
        args = ()
        if state is not None:
            query += " WHERE state=%s"
            args = (state.value,)
        return conn.execute(query + " ORDER BY booking DESC LIMIT %s OFFSET %s",
                            (*args, limit, offset)).fetchall()
