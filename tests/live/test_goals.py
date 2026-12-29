import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def goals(session):
    return api.list_goals(session, include_archived=True)


@pytest.fixture(scope="module")
def goal(goals):
    return sample(sorted(goals, key=lambda g: bool(g.archived_at)), "savings goal")


def test_list_goals(goals):
    check_records(goals, api.Goal)
    assert all(g.name for g in goals)


def test_get_goal(session, goal):
    check_detail(api.get_goal(session, goal.id), api.Goal, goal.id)


def test_list_goal_events(session, goal):
    events = api.list_goal_events(session, goal.id)
    check_records(events, api.GoalEvent)
    assert all(e.goal and e.goal.id == goal.id for e in events)


def test_get_goal_budget_amounts(session, goal, period):
    month = period[0]
    amounts = api.get_goal_budget_amounts(session, goal.id, month, month)
    assert all(
        isinstance(a, api.GoalBudgetAmount) and a.month == month for a in amounts
    )


def test_get_debt_paydown_plan(session):
    plan = api.get_debt_paydown_plan(session)
    assert isinstance(plan, api.DebtPaydownPlan)
    assert plan.method == api.DebtPaydownMethod.PLANNED
    check_records(plan.accounts, api.DebtPaydownAccount)
    if not any(a.is_projected for a in plan.accounts):
        assert plan.projected_interest is None and plan.debt_free_date is None
