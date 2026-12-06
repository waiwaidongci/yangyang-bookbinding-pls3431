from enum import StrEnum


class Role(StrEnum):
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    READER = "reader"


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Verdict(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class Ruling(StrEnum):
    RETEST = "retest"
    NO_RETEST = "no_retest"


class InspectionState(StrEnum):
    AWAITING_MEASUREMENT = "awaiting_measurement"
    SETTLED = "settled"
    FULL_INSPECTION = "full_inspection"


class OrderState(StrEnum):
    ORDERED = "ordered"
    CLAIMED = "claimed"
    RETURNED = "returned"
