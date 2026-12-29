import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def accounts(session):
    return api.list_accounts(session)


def test_list_accounts(accounts):
    check_records(accounts, api.Account)
    assert all(a.display_name and isinstance(a.is_asset, bool) for a in accounts)


def test_get_account(session, accounts):
    account = sample(accounts, "account")
    detail = check_detail(api.get_account(session, account.id), api.Account, account.id)
    assert detail.is_liability == account.is_liability


def test_get_account_history(session, accounts):
    account = sample(accounts, "account")
    points = api.get_account_history(session, account.id)
    assert all(isinstance(p, api.AccountHistoryPoint) and p.date for p in points)
    assert all(p.account_id == account.id for p in points)


def test_get_historical_balances(session, period):
    balances = api.get_historical_balances(session, period[1])
    assert all(isinstance(b, api.AccountBalance) and b.account_id for b in balances)
    assert len({b.account_id for b in balances}) == len(balances)


def test_get_net_worth_performance(session, period):
    start, end = period
    points = api.get_net_worth_performance(session, start_date=start, end_date=end)
    assert all(
        isinstance(p, api.NetWorthSnapshot) and start <= p.date <= end for p in points
    )


def test_get_net_worth_breakdown(session, period):
    points = api.get_net_worth_breakdown(session, period[0], "month")
    assert all(
        isinstance(p, api.NetWorthBreakdownPoint) and p.date and p.account_type
        for p in points
    )


def test_list_account_groups(session):
    groups = api.list_account_groups(session)
    check_records(groups, api.AccountGroup)
    assert groups == sorted(groups, key=lambda g: g.position)


def test_get_account_group_history(session, period):
    points = api.get_account_group_history(session, period[0])
    assert all(isinstance(p, api.AccountGroupHistoryPoint) and p.date for p in points)
