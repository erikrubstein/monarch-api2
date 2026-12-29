import pytest

from monarch_api import recurring_legacy as legacy

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def streams(session):
    return legacy.list_recurring_streams(session)


def test_list_recurring_streams(streams):
    check_records(streams, legacy.RecurringStream)


def test_get_recurring_stream(session, streams):
    stream = sample(streams, "legacy recurring stream")
    detail = legacy.get_recurring_stream(session, stream.id)
    check_detail(detail, legacy.RecurringStream, stream.id)


def test_list_recurring_occurrences(session, period):
    items = legacy.list_recurring_occurrences(session, *period)
    assert all(
        isinstance(item, legacy.RecurringOccurrence) and item.recurring_id
        for item in items
    )
    assert all(period[0] <= item.date <= period[1] for item in items)


def test_get_recurring_summary(session, period):
    summary = legacy.get_recurring_summary(session, *period)
    assert isinstance(summary, legacy.RecurringSummary)
    for bucket in (summary.expense, summary.income, summary.credit_card):
        assert isinstance(bucket, legacy.RecurringSummaryBucket)
        assert bucket.total is not None
