import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def holdings(session):
    return api.list_holdings(session)


@pytest.fixture(scope="module")
def securities(session):
    # Public search term also works for households without investments.
    return api.search_securities(session, "AAPL", limit=5)


def test_list_investment_accounts(session):
    check_records(api.list_investment_accounts(session), api.InvestmentAccount)


def test_get_portfolio(session, period):
    portfolio = api.get_portfolio(session, start_date=period[0], end_date=period[1])
    assert isinstance(portfolio, api.Portfolio)
    check_records(portfolio.holdings, api.Holding)
    assert all(p.date for p in portfolio.performance)


def test_list_holdings(holdings):
    check_records(holdings, api.Holding)
    assert all(h.account and h.account.id for h in holdings)


def test_get_holding(session, holdings):
    holding = sample(holdings, "holding")
    check_detail(api.get_holding(session, holding.id), api.Holding, holding.id)


def test_get_holding_performance(session, holdings, period):
    holding = sample(
        (h for h in holdings if h.security and h.security.ticker), "priced holding"
    )
    performance = api.get_holding_performance(
        session, holding.id, start_date=period[0], end_date=period[1]
    )
    if performance is None:
        pytest.skip("No historical performance for sampled security")
    assert isinstance(performance, api.InvestmentPerformance)
    assert performance.security and performance.security.id == holding.security.id
    assert all(p.date for p in performance.points)


def test_search_securities(securities):
    check_records(securities, api.Security)
    assert 0 < len(securities) <= 5
    assert any(s.ticker == "AAPL" for s in securities)


def test_get_security(session, securities):
    security = sample(securities, "security")
    check_detail(api.get_security(session, security.id), api.Security, security.id)
