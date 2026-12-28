from __future__ import annotations

from datetime import date
from unittest.mock import Mock

import pytest

import monarch_api as api
from monarch_api import recurring_legacy
from monarch_api.functions import recurring
from monarch_api.functions import recurring_legacy as legacy_functions


@pytest.fixture
def session() -> api.AuthSession:
    return api.AuthSession(token="test")


@pytest.fixture(autouse=True)
def graphql(monkeypatch) -> Mock:
    request = Mock()
    monkeypatch.setattr(recurring, "graphql_request", request)
    return request


def _stream(id_="one", **kwargs):
    return {
        "id": id_,
        "name": "Subscription",
        "merchant": {"id": "same", "name": "Provider"},
        "frequency": "monthly",
        "cadence": {"interval": 1, "unit": "month"},
        "amount": -10,
        "recurringType": "expense",
        "isActive": True,
        "isNew": False,
        "status": "paid",
        "nextForecastedTransaction": {"date": "2026-02-15", "amount": -10},
        **kwargs,
    }


def _period(*streams):
    return {
        "recurrenceGroupsForPeriod": [
            {"id": f"period-{s['id']}", "recurrenceGroup": s, "status": "upcoming"}
            for s in streams
        ]
    }


def _assert_mutation(graphql, operation, expected, index=-1):
    _, name, query, variables = graphql.call_args_list[index].args
    assert name == "Common_" + operation
    assert f"mutation {name}($input: {operation}Input!)" in query
    assert f"{operation[0].lower() + operation[1:]}(input: $input)" in query
    assert variables == {"input": expected}


def test_legacy_namespace_preserves_original_reads(session, graphql, monkeypatch):
    legacy = Mock(
        return_value={
            "recurringTransactionStreams": [
                {
                    "stream": {
                        "id": "legacy",
                        "baseDate": "2025-01-01",
                        "reviewStatus": "pending",
                    }
                }
            ]
        }
    )
    monkeypatch.setattr(legacy_functions, "graphql_request", legacy)
    streams = recurring_legacy.list_recurring_streams(
        session, filters=recurring_legacy.RecurringFilter(is_completed=False)
    )
    assert isinstance(streams[0], recurring_legacy.RecurringStream)
    assert not isinstance(streams[0], api.RecurringStream)
    assert streams[0].status == recurring_legacy.RecurringStatus.PENDING
    assert streams[0].base_date == "2025-01-01"
    assert legacy.call_args.args[3]["filters"] == {"isCompleted": False}
    assert "recurringTransactionStreams" in legacy.call_args.args[2]
    assert (
        recurring_legacy.RecurringFrequency.EVERY_TWO_WEEKS.value == "every_two_weeks"
    )
    graphql.assert_not_called()


def test_no_switch_or_fallback_on_v2_error(session, graphql, monkeypatch):
    legacy = Mock()
    monkeypatch.setattr(legacy_functions, "graphql_request", legacy)
    graphql.side_effect = api.MonarchError("Not available")
    with pytest.raises(api.MonarchError, match="Not available"):
        api.list_recurring_streams(session)
    assert graphql.call_count == 1
    assert "recurrenceGroupsForPeriod" in graphql.call_args.args[2]
    legacy.assert_not_called()


def test_independent_streams_and_detail(session, graphql):
    a = _stream(userNextChargeAmount=0, userNextChargeDate="2026-02-01")
    b = _stream("two", name="Storage", isNew=True, ownedByUser={"id": "owner"})
    graphql.side_effect = [
        _period(a, b),
        {"recurrenceGroup": b},
        {"recurrenceGroup": None},
    ]
    first, second = api.list_recurring_streams(session)
    assert [first.id, second.id] == ["one", "two"]
    assert first.merchant == second.merchant
    assert first.next_amount == 0 and first.next_date == "2026-02-01"
    assert first.status == api.RecurringStatus.PAID
    assert not first.needs_review and second.needs_review
    assert second.owner is not None and second.owner.id == "owner"
    assert second.cadence_unit == "month" and second.cadence_interval == 1
    assert api.get_recurring_stream(session, "two") == second
    assert graphql.call_args.args[3] == {"id": "two"}
    assert api.get_recurring_stream(session, "missing") is None
    assert all(c.args[2].strip().startswith("query ") for c in graphql.call_args_list)


def test_stream_filters_and_review_state(session, graphql):
    graphql.return_value = _period(
        _stream("one", status="overdue"),
        _stream("two", status="possibly_inactive"),
        _stream("three", status="ended", isActive=False, isNew=True),
        _stream("four", isNew=True),
    )
    filters = api.RecurringFilter(
        recurring_ids=["one", "two", "three"],
        needs_review=True,
        account_ids=["a"],
        category_ids=["c"],
        merchant_ids=["same"],
        statuses=[api.RecurringStatus.OVERDUE, "possibly_inactive"],
        recurring_types=[api.RecurringType.EXPENSE],
        frequencies=[api.RecurringFrequency.EVERY_TWO_WEEKS],
        owner_user_ids=["o"],
        include_jointly_owned=False,
    )
    streams = api.list_recurring_streams(
        session, filters=filters, include_inactive=True, include_transfers=False
    )
    assert [s.id for s in streams] == ["one", "two"]
    assert graphql.call_args.args[3] == {
        "filters": {
            "accounts": ["a"],
            "categories": ["c"],
            "merchants": ["same"],
            "statuses": ["overdue", "possibly_inactive"],
            "recurringTypes": ["expense"],
            "frequencies": ["biweekly"],
            "ownershipSet": {"userIds": ["o"], "includeJointlyOwned": False},
        },
        "includeInactive": True,
        "includeTransfers": False,
        "includeOccurrences": False,
    }
    filters = api.RecurringFilter(needs_review=False)
    assert [s.id for s in api.list_recurring_streams(session, filters=filters)] == [
        "three"
    ]


def test_occurrences_keep_scheduled_dates_and_payment_status(session, graphql):
    data = _period(_stream(), _stream("two"))
    rows = data["recurrenceGroupsForPeriod"]
    rows[0]["occurrences"] = [
        {
            "date": "2026-01-12",
            "occurrenceDate": "2026-01-10",
            "status": "paid",
            "transaction": {"id": "tx"},
            "amount": -10,
        },
        {
            "date": "2026-01-02",
            "occurrenceDate": "2026-01-02",
            "status": "overdue",
            "isSkipped": True,
        },
    ]
    rows[1]["occurrences"] = [
        {"date": "2026-01-07", "occurrenceDate": "2026-01-07", "status": "overdue"}
    ]
    graphql.return_value = data
    skipped, late, paid = api.list_recurring_occurrences(
        session, date(2026, 1, 1), "2026-01-31"
    )
    assert skipped.is_skipped and not skipped.is_late and not skipped.is_completed
    assert late.is_late and late.recurring_id == "two"
    assert paid.is_completed and paid.transaction_id == "tx"
    assert paid.recurring_id == "one" and paid.scheduled_date == "2026-01-10"
    assert (
        paid.date == "2026-01-12" and paid.status == api.RecurringOccurrenceStatus.PAID
    )
    assert graphql.call_args.args[3]["includeOccurrences"] is True
    assert graphql.call_args.args[3]["startDate"] == "2026-01-01"
    assert graphql.call_args.args[3]["endDate"] == "2026-01-31"


def test_transaction_links_are_not_inferred_from_merchants(session, graphql):
    merchant = {"id": "m", "recurringTransactionStream": {"id": "legacy"}}
    row = {
        "id": "t",
        "merchant": merchant,
        "isRecurring": False,
        "recurrenceGroup": {"id": "g"},
    }
    graphql.return_value = {"recurrenceGroup": {"transactions": [row]}}
    [transaction] = api.list_recurring_transactions(session, "g")
    assert transaction.recurring_id == "g" and transaction.is_recurring
    assert "recurrenceGroup(includeTransfers: true)" in graphql.call_args.args[2]
    assert graphql.call_args.args[3] == {"id": "g"}
    unlinked = api.Transaction.from_api(
        {**row, "recurrenceGroup": None, "isRecurring": True}
    )
    assert unlinked.recurring_id is None and not unlinked.is_recurring
    graphql.return_value = {"recurrenceGroup": {"transactions": []}}
    assert api.list_recurring_transactions(session, "g") == []


def test_summary_has_transfers_and_rejects_list_only_filters(session, graphql):
    dates = ("2026-01-01", "2026-01-31")
    graphql.return_value = {
        "aggregatedRecurrenceGroups": {
            "expense": {"total": -20},
            "income": {"completed": 120},
            "creditCard": {"pendingAmountCount": 1},
            "transfer": {"count": 2, "total": 50},
        }
    }
    result = api.get_recurring_summary(session, *dates)
    assert result.transfer.count == 2 and result.transfer.total == 50
    assert result.expense.total == -20 and result.income.completed == 120
    assert result.credit_card.pending_amount_count == 1
    assert graphql.call_args.args[3]["includeTransfers"] is True
    for filters in (
        api.RecurringFilter(needs_review=False),
        api.RecurringFilter(recurring_ids=["g"]),
    ):
        with pytest.raises(ValueError, match="lists"):
            api.get_recurring_summary(session, *dates, filters=filters)
    with pytest.raises(ValueError, match="start_date"):
        api.get_recurring_summary(session, *reversed(dates))
    assert graphql.call_count == 1


def test_create_with_existing_merchant_returns_new_group_directly(session, graphql):
    graphql.return_value = {
        "createRecurrenceGroup": {"recurrenceGroup": _stream("two")}
    }
    result = api.create_recurring_stream(
        session,
        "same",
        name="Storage",
        amount=-10,
        next_date=date(2026, 2, 15),
        frequency=api.RecurringFrequency.MONTHLY,
        transaction_ids=["a", "b"],
    )
    assert result.id == "two"
    _assert_mutation(
        graphql,
        "CreateRecurrenceGroup",
        {
            "merchantId": "same",
            "name": "Storage",
            "transactionIds": ["a", "b"],
            "userNextChargeAmount": -10,
            "userNextChargeDate": "2026-02-15",
            "cadenceUnit": "month",
            "cadenceInterval": 1,
        },
    )
    assert graphql.call_count == 1


def test_custom_cadence_without_transactions(session, graphql):
    graphql.return_value = {"createRecurrenceGroup": {"recurrenceGroup": _stream()}}
    api.create_recurring_stream(
        session,
        "same",
        cadence_unit="week",
        cadence_interval=6,
        amount=50,
        next_date="2026-01-01",
        is_active=False,
    )
    _assert_mutation(
        graphql,
        "CreateRecurrenceGroup",
        {
            "merchantId": "same",
            "userNextChargeAmount": 50,
            "userNextChargeDate": "2026-01-01",
            "transactionIds": [],
            "cadenceUnit": "week",
            "cadenceInterval": 6,
            "isActive": False,
        },
    )


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"frequency": "custom"},
        {"cadence_unit": "week", "cadence_interval": 53},
        {"cadence_unit": "month", "cadence_interval": 0},
        {"frequency": "weekly", "cadence_unit": "week", "cadence_interval": 1},
        {"frequency": "monthly", "transaction_ids": "not-a-list"},
    ],
)
def test_invalid_create_never_writes(session, graphql, options):
    with pytest.raises(ValueError):
        api.create_recurring_stream(
            session, "same", amount=-10, next_date="2026-02-01", **options
        )
    graphql.assert_not_called()


def test_update_only_provided_fields_and_mark_inactive(session, graphql):
    graphql.side_effect = [
        {"updateRecurrenceGroup": {"recurrenceGroup": _stream(name="Renamed")}},
        {
            "setRecurrenceGroupActiveStatus": {
                "recurrenceGroup": _stream(isActive=False, status="ended")
            }
        },
    ]
    result = api.update_recurring_stream(
        session, "one", name="Renamed", amount=0, is_active=False
    )
    assert result.status == api.RecurringStatus.INACTIVE
    _assert_mutation(
        graphql,
        "UpdateRecurrenceGroup",
        {
            "id": "one",
            "name": "Renamed",
            "userNextChargeAmount": 0,
        },
        0,
    )
    _assert_mutation(
        graphql,
        "SetRecurrenceGroupActiveStatus",
        {
            "recurrenceGroupId": "one",
            "isActive": False,
        },
    )


def test_frequency_change_preserves_payment_history_and_uses_returned_id(
    session, graphql
):
    graphql.side_effect = [
        {"recurrenceGroup": _stream(transactions=[{"id": "t"}])},
        {"changeRecurrenceGroupFrequency": {"recurrenceGroup": _stream("new")}},
        {"updateRecurrenceGroup": {"recurrenceGroup": _stream("new", name="Renamed")}},
    ]
    result = api.update_recurring_stream(
        session,
        "one",
        name="Renamed",
        frequency="weekly",
        amount=-5,
        next_date="2026-02-02",
    )
    assert result.id == "new"
    _assert_mutation(
        graphql,
        "ChangeRecurrenceGroupFrequency",
        {
            "recurrenceGroupId": "one",
            "firstPaymentDate": "2026-02-02",
            "amount": -5,
            "cadenceUnit": "week",
            "cadenceInterval": 1,
        },
        1,
    )
    _assert_mutation(graphql, "UpdateRecurrenceGroup", {"id": "new", "name": "Renamed"})


def test_change_unpaid_schedule_in_place(session, graphql):
    graphql.side_effect = [
        {
            "recurrenceGroup": _stream(
                transactions=[{"id": "past"}],
                frequencyChanges=[{"transactionIds": ["past"]}],
            )
        },
        {"updateRecurrenceGroup": {"recurrenceGroup": _stream()}},
    ]
    api.update_recurring_stream(
        session, "one", frequency=api.RecurringFrequency.TWICE_A_MONTH
    )
    _assert_mutation(
        graphql, "UpdateRecurrenceGroup", {"id": "one", "cadenceUnit": "semimonth"}
    )


def test_confirm_and_remove_target_individual_stream(session, graphql):
    graphql.side_effect = [
        {"approveRecurrenceGroup": {"success": True}},
        {"markRecurrenceGroupNotRecurring": {"success": True}},
    ]
    assert api.confirm_recurring_stream(session, "one")
    _assert_mutation(graphql, "ApproveRecurrenceGroup", {"recurrenceGroupId": "one"})
    assert api.remove_recurring_stream(session, "two")
    _assert_mutation(
        graphql, "MarkRecurrenceGroupNotRecurring", {"recurrenceGroupId": "two"}
    )


def test_skip_and_undo_use_the_same_scheduled_date(session, graphql):
    graphql.side_effect = [
        {
            "updateRecurrenceGroupOccurrenceOverride": {
                "occurrenceOverride": {"isSkippedOccurrence": True}
            }
        },
        {"removeRecurrenceGroupOccurrenceOverride": {"success": True}},
    ]
    expected = {"recurrenceGroupId": "one", "occurrenceDate": "2026-01-05"}
    assert api.skip_recurring_occurrence(session, "one", date(2026, 1, 5))
    _assert_mutation(
        graphql,
        "UpdateRecurrenceGroupOccurrenceOverride",
        {
            **expected,
            "transactionId": None,
        },
    )
    assert api.unskip_recurring_occurrence(session, "one", "2026-01-05")
    _assert_mutation(graphql, "RemoveRecurrenceGroupOccurrenceOverride", expected)


def test_failed_mutations_do_not_fall_back_or_continue(session, graphql):
    graphql.return_value = {
        "updateRecurrenceGroup": {"errors": [{"message": "Invalid date"}]}
    }
    with pytest.raises(api.MonarchError, match="Invalid date"):
        api.update_recurring_stream(
            session, "one", next_date="2026-02-01", is_active=False
        )
    assert graphql.call_count == 1
    graphql.return_value = {
        "updateRecurrenceGroupOccurrenceOverride": {
            "errors": {"message": "Already paid"},
        }
    }
    with pytest.raises(api.MonarchError, match="Already paid"):
        api.skip_recurring_occurrence(session, "one", "2026-01-05")
