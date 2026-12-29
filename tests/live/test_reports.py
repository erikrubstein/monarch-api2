from uuid import uuid4

import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def saved_reports(session):
    return api.list_saved_reports(session)


def test_list_saved_reports(saved_reports):
    check_records(saved_reports, api.SavedReport)
    assert all(r.name for r in saved_reports)


def test_get_saved_report(session, saved_reports):
    saved = sample(saved_reports, "saved report")
    detail = check_detail(
        api.get_saved_report(session, saved.id), api.SavedReport, saved.id
    )
    assert detail.filters == saved.filters
    assert detail.group_by == saved.group_by


def test_missing_saved_report(session):
    # Lookup is local to the authenticated household's list of saved reports.
    assert api.get_saved_report(session, str(uuid4())) is None


def test_get_report_data(session, period):
    filters = api.TransactionFilter(
        start_date=period[0],
        end_date=period[1],
        transaction_visibility=api.TransactionVisibility.VISIBLE_ONLY,
        is_pending=False,
    )
    report = api.get_report_data(session, filters=filters)
    page = api.list_transactions(session, filters=filters, limit=1)
    assert isinstance(report, api.ReportResult)
    assert all(isinstance(row, api.ReportRow) for row in report.rows)
    assert report.summary.count == page.total_count
