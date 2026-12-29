from datetime import date, timedelta

import pytest

import monarch_api as api

from .checks import sample


@pytest.fixture(scope="module")
def budget(session, period):
    return api.get_budget(session, period[0])


def test_get_budget(budget, period):
    assert isinstance(budget, api.Budget)
    assert budget.start_month == budget.end_month == period[0]
    assert isinstance(budget.budget_system, api.BudgetSystem)
    assert all(
        isinstance(row, api.BudgetPaydownRow) and row.account.id
        for row in budget.paydown
    )


def test_list_budget_months(session, period):
    start = (
        (date.fromisoformat(period[0]) - timedelta(days=1)).replace(day=1).isoformat()
    )
    months = api.list_budget_months(session, start, period[0])
    assert [m.start_month for m in months] == [start, period[0]]
    for month in months:
        assert month.start_month == month.end_month
        for row in month.categories + month.groups + month.paydown:
            assert all(amount.month == month.start_month for amount in row.amounts)


def test_get_budget_category(session, budget):
    row = sample(budget.categories, "budget category")
    detail = api.get_budget_category(session, budget.start_month, row.category.id)
    assert isinstance(detail, api.BudgetCategoryRow)
    assert detail.category.id == row.category.id
    assert [a.month for a in detail.amounts] == [a.month for a in row.amounts]


def test_get_budget_settings(session, budget):
    settings = api.get_budget_settings(session)
    assert isinstance(settings, api.BudgetSettings)
    assert settings.budget_system == budget.budget_system


def test_get_flex_rollover_settings(session):
    settings = api.get_flex_rollover_settings(session)
    assert isinstance(settings, api.FlexRolloverSettings)
    assert isinstance(settings.budget_system, api.BudgetSystem)
    if settings.rollover_period:
        assert settings.rollover_period.id
