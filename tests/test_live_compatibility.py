"""Offline safety and coverage tests for the opt-in live suite."""

import inspect
from importlib import import_module
from pkgutil import iter_modules
from unittest.mock import Mock

import httpx
import live
import pytest
from live.guard import READS, Incompatible, Unavailable, install_guard, read_operation

import monarch_api as api
from monarch_api.functions import accounts


def test_live_read_coverage():
    expected = {
        (func.__module__.split(".")[-1], name)
        for source in (api, api.recurring_legacy)
        for name, func in inspect.getmembers(source, inspect.isfunction)
        if name.startswith(("get_", "list_", "search_"))
    }
    covered = {
        (module.name.removeprefix("test_"), name.removeprefix("test_"))
        for module in iter_modules(live.__path__)
        if module.name.startswith("test_")
        for name, func in inspect.getmembers(
            import_module(f"live.{module.name}"), inspect.isfunction
        )
        if name.startswith(("test_get_", "test_list_", "test_search_"))
    }
    assert covered == expected


def test_only_single_named_queries_are_approved():
    for document in READS:
        operation, _ = read_operation(document)
        assert operation.name
    for document in (
        "mutation Common_GetAccounts { write }",
        "query Read { value } mutation Write { write }",
        "subscription Subscribe { value }",
    ):
        with pytest.raises(Incompatible):
            read_operation(document)


@pytest.fixture
def transport(monkeypatch):
    # The fake is underneath the guard: a failed guard can never reach the network.
    send = Mock()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    install_guard(monkeypatch)
    return send


def test_guard_blocks_writes_and_unapproved_reads(transport):
    session = api.AuthSession(token="test")
    for attempt in (
        lambda: api.create_session("test", "test"),
        lambda: api.update_account(session, "test", notes="test"),
        lambda: api.graphql_request(
            session, "Common_GetAccounts", "query Common_GetAccounts { other }"
        ),
        lambda: api.graphql_request(session, "Wrong", accounts.LIST_ACCOUNTS_QUERY),
        lambda: api.graphql_request(
            session,
            "Common_GetAccounts",
            accounts.LIST_ACCOUNTS_QUERY + " mutation Write { write }",
        ),
        lambda: api.rest_request(session, "GET", "/graphql"),
        lambda: httpx.get("https://example.invalid/attachment"),
        lambda: httpx.post(
            "https://example.invalid/graphql",
            json={
                "operationName": "Common_GetAccounts",
                "query": accounts.LIST_ACCOUNTS_QUERY,
                "variables": {},
            },
        ),
        lambda: httpx.post("https://api.monarch.com/graphql", json=[{}]),
    ):
        with pytest.raises(Incompatible):
            attempt()
    transport.assert_not_called()


def test_guard_allows_reads_and_checks_nested_fields(transport):
    session = api.AuthSession(token="test")
    transport.return_value = httpx.Response(200, json={"data": {"accounts": []}})
    assert api.list_accounts(session) == []
    transport.return_value = httpx.Response(
        200, json={"data": {"accounts": [{"id": "private"}]}}
    )
    with pytest.raises(Incompatible, match="Missing response field") as error:
        api.list_accounts(session)
    assert "private" not in str(error.value)


@pytest.mark.parametrize("value", [None, {}, [None], ["private"]])
def test_guard_rejects_malformed_lists_before_client_fallback(transport, value):
    transport.return_value = httpx.Response(200, json={"data": {"accounts": value}})
    with pytest.raises(Incompatible, match="Expected list of records"):
        api.list_accounts(api.AuthSession(token="test"))


def test_guard_honors_conditional_selections(transport):
    session = api.AuthSession(token="test")
    tag = {"id": "test", "name": "test", "color": None, "order": 1}
    transport.return_value = httpx.Response(
        200, json={"data": {"householdTransactionTags": [tag]}}
    )
    assert api.list_tags(session)[0].id == "test"
    with pytest.raises(Incompatible, match="transactionCount"):
        api.list_tags(session, include_transaction_count=True)


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(401), Unavailable),
        (httpx.Response(429), Unavailable),
        (httpx.Response(503), Unavailable),
        (
            httpx.Response(200, json={"errors": [{"message": "not authenticated"}]}),
            Unavailable,
        ),
        (httpx.Response(200, json={"errors": [{"message": "private"}]}), Incompatible),
        (httpx.Response(200, json={"data": {}}), Incompatible),
        (httpx.Response(200, text="private"), Incompatible),
        (
            httpx.Response(302, headers={"Location": "https://example.invalid"}),
            Incompatible,
        ),
    ],
)
def test_guard_distinguishes_service_errors(transport, response, expected):
    transport.return_value = response
    with pytest.raises(expected) as error:
        api.get_current_user(api.AuthSession(token="test"))
    assert "private" not in str(error.value)
    transport.assert_called_once()


def test_connection_errors_are_sanitized(transport):
    transport.side_effect = httpx.ConnectTimeout("private")
    with pytest.raises(Unavailable, match="Could not reach Monarch"):
        api.get_current_user(api.AuthSession(token="test"))
