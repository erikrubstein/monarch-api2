import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def streams(session):
    return api.list_recurring_streams(session)


def test_list_recurring_streams(streams):
    check_records(streams, api.RecurringStream)
    assert all(s.frequency for s in streams)


def test_get_recurring_stream(session, streams):
    stream = sample(streams, "Recurring 2.0 stream")
    detail = check_detail(
        api.get_recurring_stream(session, stream.id), api.RecurringStream, stream.id
    )
    assert detail.frequency == stream.frequency


def test_list_recurring_transactions(session, streams):
    stream = sample(streams, "Recurring 2.0 stream")
    transactions = api.list_recurring_transactions(session, stream.id)
    check_records(transactions, api.Transaction)
    assert all(tx.recurring_id == stream.id for tx in transactions)


def test_list_recurring_occurrences(session, period):
    items = api.list_recurring_occurrences(session, *period)
    assert all(isinstance(item, api.RecurringOccurrence) for item in items)
    assert all(
        item.recurring_id and item.scheduled_date and item.status for item in items
    )
    assert [item.date for item in items] == sorted(item.date for item in items)


def test_get_recurring_summary(session, period):
    summary = api.get_recurring_summary(session, *period)
    assert isinstance(summary, api.RecurringSummary)
    for bucket in (
        summary.expense,
        summary.income,
        summary.credit_card,
        summary.transfer,
    ):
        assert isinstance(bucket, api.RecurringSummaryBucket)
        assert bucket.total is not None
