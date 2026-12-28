from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import date
from math import isfinite

from monarch_api.functions.common import MonarchError, graphql_request
from monarch_api.functions.transactions import TRANSACTION_FIELDS
from monarch_api.types.auth import AuthSession
from monarch_api.types.common import JsonDict
from monarch_api.types.recurring import (
    RecurringFilter,
    RecurringFrequency,
    RecurringOccurrence,
    RecurringStream,
    RecurringSummary,
)
from monarch_api.types.transactions import Transaction

RECURRING_STREAM_FIELDS = """
fragment RecurringStreamFields on RecurrenceGroup {
  id
  name
  frequency
  cadence { interval unit }
  recurringType
  amount
  isApproximate
  isNew
  isActive
  endedAt
  status
  overdueSince
  nextForecastedTransaction { date amount }
  userNextChargeDate
  userNextChargeAmount
  merchant { id name logoUrl }
  account { id displayName icon logoUrl }
  category { id name icon }
  ownedByUser { id displayName profilePictureUrl }
}
"""

LIST_RECURRING_STREAMS_QUERY = (
    """
query Common_RecurrenceGroups(
  $startDate: Date
  $endDate: Date
  $filters: RecurrenceGroupFilter
  $includeInactive: Boolean
  $includeTransfers: Boolean
  $includeOccurrences: Boolean!
) {
  recurrenceGroupsForPeriod(
    startDate: $startDate
    endDate: $endDate
    filters: $filters
    includeInactive: $includeInactive
    includeTransfers: $includeTransfers
  ) {
    recurrenceGroup { ...RecurringStreamFields }
    occurrences @include(if: $includeOccurrences) {
      date
      occurrenceDate
      status
      amount
      isSkipped
      transaction { id }
      account { id displayName icon logoUrl }
      category { id name icon }
      ownedByUser { id displayName profilePictureUrl }
    }
  }
}
"""
    + RECURRING_STREAM_FIELDS
)

GET_RECURRING_STREAM_QUERY = (
    """
query Common_RecurrenceGroupDetail($id: ID!) {
  recurrenceGroup(id: $id) { ...RecurringStreamFields }
}
"""
    + RECURRING_STREAM_FIELDS
)

LIST_RECURRING_TRANSACTIONS_QUERY = (
    """
query Common_RecurrenceGroupTransactions($id: ID!) {
  recurrenceGroup(id: $id) {
    transactions { ...TransactionFields }
  }
}
"""
    + TRANSACTION_FIELDS
)

RECURRING_SUMMARY_QUERY = """
query Common_AggregatedRecurrenceGroups(
  $startDate: Date!
  $endDate: Date!
  $filters: RecurrenceGroupFilter
  $includeInactive: Boolean
  $includeTransfers: Boolean
) {
  aggregatedRecurrenceGroups(
    startDate: $startDate
    endDate: $endDate
    filters: $filters
    includeInactive: $includeInactive
    includeTransfers: $includeTransfers
  ) {
    expense { completed remaining total count pendingAmountCount }
    income { completed remaining total }
    creditCard { completed remaining total count pendingAmountCount }
    transfer { completed remaining total count }
  }
}
"""


_CADENCES: dict[RecurringFrequency, tuple[str, int | None]] = {
    RecurringFrequency.WEEKLY: ("week", 1),
    RecurringFrequency.EVERY_TWO_WEEKS: ("week", 2),
    RecurringFrequency.TWICE_A_MONTH: ("semimonth", None),
    RecurringFrequency.EVERY_FOUR_WEEKS: ("week", 4),
    RecurringFrequency.MONTHLY: ("month", 1),
    RecurringFrequency.EVERY_TWO_MONTHS: ("month", 2),
    RecurringFrequency.QUARTERLY: ("month", 3),
    RecurringFrequency.EVERY_FOUR_MONTHS: ("month", 4),
    RecurringFrequency.EVERY_SIX_MONTHS: ("month", 6),
    RecurringFrequency.YEARLY: ("year", 1),
}


def list_recurring_streams(
    session: AuthSession,
    *,
    filters: RecurringFilter | None = None,
    include_inactive: bool = False,
    include_transfers: bool = True,
) -> list[RecurringStream]:
    """List independent subscriptions, bills, paychecks and transfers."""
    return [
        stream
        for stream, _ in _streams_for_period(
            session, filters, include_inactive, include_transfers
        )
    ]


def get_recurring_stream(
    session: AuthSession, recurring_id: str
) -> RecurringStream | None:
    data = graphql_request(
        session,
        "Common_RecurrenceGroupDetail",
        GET_RECURRING_STREAM_QUERY,
        {"id": recurring_id},
    )
    group = data.get("recurrenceGroup")
    return RecurringStream.from_api(group) if isinstance(group, dict) else None


def list_recurring_transactions(
    session: AuthSession, recurring_id: str
) -> list[Transaction]:
    """Return actual transactions linked to this stream, not forecasts."""
    data = graphql_request(
        session,
        "Common_RecurrenceGroupTransactions",
        LIST_RECURRING_TRANSACTIONS_QUERY,
        {"id": recurring_id},
    )
    group = _payload(data, "recurrenceGroup")
    return [Transaction.from_api(item) for item in group.get("transactions") or []]


def list_recurring_occurrences(
    session: AuthSession,
    start_date: date | str,
    end_date: date | str,
    *,
    filters: RecurringFilter | None = None,
    include_inactive: bool = False,
    include_transfers: bool = True,
) -> list[RecurringOccurrence]:
    """Return individual payments in date order, including forecasts and skips."""
    rows = _streams_for_period(
        session, filters, include_inactive, include_transfers, start_date, end_date
    )
    items = [
        RecurringOccurrence.from_api(item, stream)
        for stream, row in rows
        for item in row.get("occurrences") or []
    ]
    return sorted(items, key=lambda item: item.date)


def get_recurring_summary(
    session: AuthSession,
    start_date: date | str,
    end_date: date | str,
    *,
    filters: RecurringFilter | None = None,
    include_inactive: bool = False,
    include_transfers: bool = True,
) -> RecurringSummary:
    if filters and (
        filters.recurring_ids is not None or filters.needs_review is not None
    ):
        raise ValueError("recurring_ids and needs_review are only supported for lists.")
    data = graphql_request(
        session,
        "Common_AggregatedRecurrenceGroups",
        RECURRING_SUMMARY_QUERY,
        _period_variables(
            filters, include_inactive, include_transfers, start_date, end_date
        ),
    )
    return RecurringSummary.from_api(_payload(data, "aggregatedRecurrenceGroups"))


def create_recurring_stream(
    session: AuthSession,
    merchant_id: str,
    *,
    amount: float,
    next_date: date | str,
    frequency: RecurringFrequency | str | None = None,
    cadence_unit: str | None = None,
    cadence_interval: int | None = None,
    name: str | None = None,
    transaction_ids: Sequence[str] | None = None,
    is_active: bool = True,
) -> RecurringStream:
    """Create one stream. Use negative amounts for expenses and positive for income."""
    schedule = _schedule(frequency, cadence_unit, cadence_interval)
    if not schedule:
        raise ValueError("Specify frequency or a custom cadence.")
    if not merchant_id.strip():
        raise ValueError("merchant_id is required.")
    if isinstance(transaction_ids, str) or (
        transaction_ids and len(transaction_ids) > 500
    ):
        raise ValueError("transaction_ids must be a sequence of at most 500 IDs.")
    values = {
        "merchantId": merchant_id,
        "transactionIds": list(transaction_ids or []),
        **schedule,
        **_stream_edits(name, amount, next_date),
    }
    if not is_active:
        values["isActive"] = False
    return _mutate_stream(session, "CreateRecurrenceGroup", values)


def update_recurring_stream(
    session: AuthSession,
    recurring_id: str,
    *,
    name: str | None = None,
    amount: float | None = None,
    next_date: date | str | None = None,
    frequency: RecurringFrequency | str | None = None,
    cadence_unit: str | None = None,
    cadence_interval: int | None = None,
    is_active: bool | None = None,
) -> RecurringStream:
    """Edit the next charge or schedule. Mark inactive to keep past payments."""
    changes = _stream_edits(name, amount, next_date)
    schedule = _schedule(frequency, cadence_unit, cadence_interval)
    updated = None
    if schedule:
        current, has_payments = _current_schedule(session, recurring_id)
        if (current.cadence_unit, current.cadence_interval) == (
            schedule["cadenceUnit"],
            schedule.get("cadenceInterval"),
        ):
            updated = current
        elif has_payments:
            # Start a new schedule without reinterpreting previous payments.
            first_date = changes.pop("userNextChargeDate", current.next_date)
            first_amount = changes.pop("userNextChargeAmount", current.next_amount)
            if first_amount is None:
                first_amount = current.amount
            if first_date is None or first_amount is None:
                raise ValueError(
                    "Changing this schedule requires next_date and amount."
                )
            updated = _mutate_stream(
                session,
                "ChangeRecurrenceGroupFrequency",
                {
                    "recurrenceGroupId": recurring_id,
                    **schedule,
                    "firstPaymentDate": first_date,
                    "amount": first_amount,
                },
            )
            recurring_id = updated.id
        else:
            changes.update(schedule)
    if changes:
        updated = _mutate_stream(
            session, "UpdateRecurrenceGroup", {"id": recurring_id, **changes}
        )
        recurring_id = updated.id
    if is_active is not None:
        updated = _mutate_stream(
            session,
            "SetRecurrenceGroupActiveStatus",
            {"recurrenceGroupId": recurring_id, "isActive": is_active},
        )
    if updated is None:
        updated = get_recurring_stream(session, recurring_id)
    if updated is None:
        raise MonarchError("Recurring stream not found.")
    return updated


def confirm_recurring_stream(session: AuthSession, recurring_id: str) -> bool:
    """Confirm a newly detected stream."""
    payload = _mutate(
        session, "ApproveRecurrenceGroup", {"recurrenceGroupId": recurring_id}
    )
    return bool(payload.get("success"))


def remove_recurring_stream(session: AuthSession, recurring_id: str) -> bool:
    """Dismiss just this pattern, without disabling detection for the merchant."""
    payload = _mutate(
        session, "MarkRecurrenceGroupNotRecurring", {"recurrenceGroupId": recurring_id}
    )
    return bool(payload.get("success"))


def skip_recurring_occurrence(
    session: AuthSession, recurring_id: str, scheduled_date: date | str
) -> bool:
    """Mark one missed payment as skipped using its scheduled date."""
    payload = _mutate(
        session,
        "UpdateRecurrenceGroupOccurrenceOverride",
        {
            "recurrenceGroupId": recurring_id,
            "occurrenceDate": _date_value(scheduled_date),
            "transactionId": None,
        },
        "occurrenceOverride { isSkippedOccurrence } errors { message }",
    )
    return bool(_payload(payload, "occurrenceOverride").get("isSkippedOccurrence"))


def unskip_recurring_occurrence(
    session: AuthSession, recurring_id: str, scheduled_date: date | str
) -> bool:
    """Undo a skip on the same stream and scheduled date."""
    payload = _mutate(
        session,
        "RemoveRecurrenceGroupOccurrenceOverride",
        {
            "recurrenceGroupId": recurring_id,
            "occurrenceDate": _date_value(scheduled_date),
        },
    )
    return bool(payload.get("success"))


def _current_schedule(
    session: AuthSession, recurring_id: str
) -> tuple[RecurringStream, bool]:
    data = graphql_request(
        session,
        "Common_RecurrenceGroupDetail",
        """
query Common_RecurrenceGroupDetail($id: ID!) {
  recurrenceGroup(id: $id) {
    ...RecurringStreamFields
    transactions { id }
    frequencyChanges { transactionIds }
  }
}
"""
        + RECURRING_STREAM_FIELDS,
        {"id": recurring_id},
    )
    group = _payload(data, "recurrenceGroup")
    previous = {
        txn_id
        for change in group.get("frequencyChanges") or []
        for txn_id in change.get("transactionIds") or []
    }
    has_payments = any(t["id"] not in previous for t in group.get("transactions") or [])
    return RecurringStream.from_api(group), has_payments


def _schedule(
    frequency: RecurringFrequency | str | None,
    unit: str | None,
    interval: int | None,
) -> JsonDict:
    if frequency is None and unit is None and interval is None:
        return {}
    if frequency is not None and frequency != RecurringFrequency.CUSTOM:
        if unit is not None or interval is not None:
            raise ValueError("Use a preset frequency or a custom cadence, not both.")
        unit, interval = _CADENCES[RecurringFrequency(frequency)]
    else:
        limit = {"week": 52, "month": 12}.get(unit or "")
        if not limit or type(interval) is not int or not 1 <= interval <= limit:
            raise ValueError("Custom cadence must be 1-52 weeks or 1-12 months.")
    result: JsonDict = {"cadenceUnit": unit}
    if interval is not None:
        result["cadenceInterval"] = interval
    return result


def _stream_edits(
    name: str | None, amount: float | None, next_date: date | str | None
) -> JsonDict:
    values: JsonDict = {}
    if name is not None:
        if not name.strip():
            raise ValueError("name cannot be empty.")
        values["name"] = name.strip()
    if amount is not None:
        if isinstance(amount, bool) or not isfinite(amount):
            raise ValueError("amount must be a finite number.")
        values["userNextChargeAmount"] = amount
    if next_date is not None:
        values["userNextChargeDate"] = _date_value(next_date)
    return values


def _mutate_stream(
    session: AuthSession, operation: str, values: JsonDict
) -> RecurringStream:
    payload = _mutate(
        session,
        operation,
        values,
        "recurrenceGroup { ...RecurringStreamFields }",
        RECURRING_STREAM_FIELDS,
    )
    return RecurringStream.from_api(_payload(payload, "recurrenceGroup"))


def _mutate(
    session: AuthSession,
    operation: str,
    values: JsonDict,
    selection: str = "success",
    fragments: str = "",
) -> JsonDict:
    field = operation[0].lower() + operation[1:]
    query = f"""
mutation Common_{operation}($input: {operation}Input!) {{
  {field}(input: $input) {{ {selection} }}
}}
{fragments}
"""
    data = graphql_request(session, f"Common_{operation}", query, {"input": values})
    payload = _payload(data, field)
    errors = payload.get("errors")
    if errors:
        if not isinstance(errors, list):
            errors = [errors]
        raise MonarchError(
            "; ".join(
                str(error.get("message") or error)
                if isinstance(error, dict)
                else str(error)
                for error in errors
            )
        )
    return payload


def _streams_for_period(
    session: AuthSession,
    filters: RecurringFilter | None,
    include_inactive: bool,
    include_transfers: bool,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
) -> Iterator[tuple[RecurringStream, JsonDict]]:
    variables = _period_variables(
        filters, include_inactive, include_transfers, start_date, end_date
    )
    variables["includeOccurrences"] = start_date is not None
    data = graphql_request(
        session, "Common_RecurrenceGroups", LIST_RECURRING_STREAMS_QUERY, variables
    )
    rows = data.get("recurrenceGroupsForPeriod")
    if not isinstance(rows, list):
        raise MonarchError("Monarch did not return recurring streams.")
    for row in rows:
        # A period row has its own id and status, distinct from the stream's.
        stream = RecurringStream.from_api(_payload(row, "recurrenceGroup"))
        if filters:
            if (
                filters.recurring_ids is not None
                and stream.id not in filters.recurring_ids
            ):
                continue
            if (
                filters.needs_review is not None
                and stream.needs_review != filters.needs_review
            ):
                continue
        yield stream, row


def _period_variables(
    filters: RecurringFilter | None,
    include_inactive: bool,
    include_transfers: bool,
    start_date: date | str | None,
    end_date: date | str | None,
) -> JsonDict:
    variables: JsonDict = {
        "includeInactive": include_inactive,
        "includeTransfers": include_transfers,
        "filters": filters.to_api() if filters else {},
    }
    if start_date is not None and end_date is not None:
        start, end = _date_value(start_date), _date_value(end_date)
        if start > end:
            raise ValueError("start_date must not be after end_date.")
        variables.update(startDate=start, endDate=end)
    return variables


def _date_value(value: date | str) -> str:
    return date.fromisoformat(str(value)).isoformat()


def _payload(data: JsonDict, key: str) -> JsonDict:
    payload = data.get(key)
    if not isinstance(payload, dict):
        raise MonarchError(f"Monarch response did not include {key}.")
    return payload
