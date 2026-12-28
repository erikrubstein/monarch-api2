from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from monarch_api.types.common import JsonDict, User
from monarch_api.types.transactions import (
    AccountReference,
    CategoryReference,
    MerchantReference,
)


class RecurringFrequency(str, Enum):
    WEEKLY = "weekly"
    EVERY_TWO_WEEKS = "biweekly"
    TWICE_A_MONTH = "semimonthly"
    EVERY_FOUR_WEEKS = "four_weekly"
    MONTHLY = "monthly"
    EVERY_TWO_MONTHS = "bimonthly"
    QUARTERLY = "quarterly"
    EVERY_FOUR_MONTHS = "four_month"
    EVERY_SIX_MONTHS = "semiyearly"
    YEARLY = "yearly"
    CUSTOM = "custom"


class RecurringType(str, Enum):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"
    CREDIT_CARD = "credit_card"


class RecurringStatus(str, Enum):
    UPCOMING = "upcoming"
    PAID = "paid"
    OVERDUE = "overdue"
    POSSIBLY_INACTIVE = "possibly_inactive"
    INACTIVE = "ended"


class RecurringOccurrenceStatus(str, Enum):
    UPCOMING = "upcoming"
    PAID = "paid"
    OVERDUE = "overdue"
    SKIPPED = "skipped"


@dataclass(slots=True)
class RecurringFilter:
    account_ids: list[str] | None = None
    category_ids: list[str] | None = None
    merchant_ids: list[str] | None = None
    frequencies: list[RecurringFrequency | str] | None = None
    recurring_types: list[RecurringType | str] | None = None
    statuses: list[RecurringStatus | str] | None = None
    owner_user_ids: list[str] | None = None
    include_jointly_owned: bool | None = None
    # These two filters apply to lists only, not Monarch's aggregate totals.
    recurring_ids: list[str] | None = None
    needs_review: bool | None = None

    def to_api(self) -> JsonDict:
        ownership = _clean(
            {
                "userIds": self.owner_user_ids,
                "includeJointlyOwned": self.include_jointly_owned,
            }
        )
        frequencies = _values(self.frequencies)
        if frequencies and "semimonthly" in frequencies:
            frequencies.extend(["semimonthly_start_mid", "semimonthly_mid_end"])
        return _clean(
            {
                "accounts": self.account_ids,
                "categories": self.category_ids,
                "merchants": self.merchant_ids,
                "frequencies": frequencies,
                "recurringTypes": _values(self.recurring_types),
                "statuses": _values(self.statuses),
                "ownershipSet": ownership or None,
            }
        )


@dataclass(slots=True)
class RecurringStream:
    id: str
    name: str
    frequency: str | None = None
    cadence_unit: str | None = None
    cadence_interval: int | None = None
    amount: float | None = None
    next_date: str | None = None
    next_amount: float | None = None
    is_active: bool | None = None
    is_approximate: bool | None = None
    is_new: bool | None = None
    status: RecurringStatus | None = None
    recurring_type: RecurringType | None = None
    overdue_since: str | None = None
    ended_at: str | None = None
    merchant: MerchantReference | None = None
    account: AccountReference | None = None
    category: CategoryReference | None = None
    owner: User | None = None
    raw: JsonDict | None = None

    @property
    def needs_review(self) -> bool:
        return bool(
            self.is_active
            and (
                self.is_new
                or self.status
                in (RecurringStatus.OVERDUE, RecurringStatus.POSSIBLY_INACTIVE)
            )
        )

    @classmethod
    def from_api(cls, data: JsonDict) -> RecurringStream:
        cadence = data.get("cadence") or {}
        forecast = data.get("nextForecastedTransaction") or {}
        next_amount = data.get("userNextChargeAmount")
        return cls(
            id=str(data["id"]),
            name=str(data.get("name") or ""),
            frequency=data.get("frequency"),
            cadence_unit=cadence.get("unit"),
            cadence_interval=cadence.get("interval"),
            amount=data.get("amount"),
            next_date=data.get("userNextChargeDate") or forecast.get("date"),
            next_amount=next_amount
            if next_amount is not None
            else forecast.get("amount"),
            is_active=data.get("isActive"),
            is_approximate=data.get("isApproximate"),
            is_new=data.get("isNew"),
            status=RecurringStatus(data["status"]) if data.get("status") else None,
            recurring_type=(
                RecurringType(data["recurringType"])
                if data.get("recurringType")
                else None
            ),
            overdue_since=data.get("overdueSince"),
            ended_at=data.get("endedAt"),
            merchant=MerchantReference.from_api(data.get("merchant")),
            account=AccountReference.from_api(data.get("account")),
            category=CategoryReference.from_api(data.get("category")),
            owner=User.from_api(data.get("ownedByUser")),
            raw=dict(data),
        )


@dataclass(slots=True)
class RecurringOccurrence:
    recurring_id: str
    date: str
    scheduled_date: str
    amount: float | None = None
    name: str = ""
    frequency: str | None = None
    status: RecurringOccurrenceStatus | None = None
    merchant: MerchantReference | None = None
    account: AccountReference | None = None
    category: CategoryReference | None = None
    owner: User | None = None
    transaction_id: str | None = None
    raw: JsonDict | None = None

    @property
    def is_skipped(self) -> bool:
        return self.status == RecurringOccurrenceStatus.SKIPPED

    @property
    def is_completed(self) -> bool:
        return self.status == RecurringOccurrenceStatus.PAID

    @property
    def is_late(self) -> bool:
        return self.status == RecurringOccurrenceStatus.OVERDUE

    @classmethod
    def from_api(cls, data: JsonDict, stream: RecurringStream) -> RecurringOccurrence:
        transaction = data.get("transaction") or {}
        status = "skipped" if data.get("isSkipped") else data.get("status")
        return cls(
            recurring_id=stream.id,
            date=data["date"],
            scheduled_date=data["occurrenceDate"],
            amount=data.get("amount"),
            name=stream.name,
            frequency=stream.frequency,
            status=RecurringOccurrenceStatus(status) if status else None,
            merchant=stream.merchant,
            account=AccountReference.from_api(data.get("account")),
            category=CategoryReference.from_api(data.get("category")),
            owner=User.from_api(data.get("ownedByUser")),
            transaction_id=str(transaction["id"]) if transaction.get("id") else None,
            raw=dict(data),
        )


@dataclass(slots=True)
class RecurringSummaryBucket:
    completed: float | None = None
    remaining: float | None = None
    total: float | None = None
    count: int | None = None
    pending_amount_count: int | None = None
    raw: JsonDict | None = None

    @classmethod
    def from_api(cls, data: JsonDict | None) -> RecurringSummaryBucket:
        data = data or {}
        return cls(
            completed=data.get("completed"),
            remaining=data.get("remaining"),
            total=data.get("total"),
            count=data.get("count"),
            pending_amount_count=data.get("pendingAmountCount"),
            raw=dict(data),
        )


@dataclass(slots=True)
class RecurringSummary:
    expense: RecurringSummaryBucket
    income: RecurringSummaryBucket
    credit_card: RecurringSummaryBucket
    transfer: RecurringSummaryBucket
    raw: JsonDict | None = None

    @classmethod
    def from_api(cls, data: JsonDict) -> RecurringSummary:
        return cls(
            expense=RecurringSummaryBucket.from_api(data.get("expense")),
            income=RecurringSummaryBucket.from_api(data.get("income")),
            credit_card=RecurringSummaryBucket.from_api(data.get("creditCard")),
            transfer=RecurringSummaryBucket.from_api(data.get("transfer")),
            raw=dict(data),
        )


def _clean(data: JsonDict) -> JsonDict:
    return {key: value for key, value in data.items() if value is not None}


def _values(values: Sequence[str] | None) -> list[str] | None:
    if values is None:
        return None
    return [value.value if isinstance(value, Enum) else value for value in values]
