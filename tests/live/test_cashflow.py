from math import isfinite

import monarch_api as api


def test_get_cashflow_summary(session, period):
    summary = api.get_cashflow_summary(session, *period)
    assert isinstance(summary, api.CashflowSummary)
    assert (summary.start_date, summary.end_date) == period
    assert all(isfinite(n) for n in (summary.income, summary.expenses, summary.savings))


def test_get_cashflow_trends(session, period):
    trends = api.get_cashflow_trends(session, *period)
    assert all(isinstance(point, api.CashflowTrendPoint) for point in trends)
    assert [(p.start_date, p.end_date) for p in trends] == [period]


def test_get_cashflow_breakdown(session, period):
    direction = api.CashflowBreakdownDirection.EXPENSES
    breakdown = api.get_cashflow_breakdown(session, *period, direction=direction)
    assert isinstance(breakdown, api.CashflowBreakdown)
    assert breakdown.direction == direction
    assert all(row.category and row.id == row.category.id for row in breakdown.rows)
    assert all(isfinite(row.amount) for row in breakdown.rows)
