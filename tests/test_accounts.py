from __future__ import annotations

from datetime import date
from unittest.mock import Mock

import pytest

import monarch_api as api
from monarch_api.functions import accounts


@pytest.fixture
def session() -> api.AuthSession:
    return api.AuthSession(token="test")


@pytest.fixture(autouse=True)
def graphql(monkeypatch) -> Mock:
    request = Mock()
    monkeypatch.setattr(accounts, "graphql_request", request)
    return request


def _group(group_id, name, position, *account_ids):
    return {
        "id": group_id,
        "name": name,
        "position": position,
        "accounts": [{"id": account_id} for account_id in account_ids],
    }


def _layout(*groups, ungrouped=()):
    return {
        "customAccountGrouping": {
            "groups": list(groups),
            "ungroupedAccounts": [{"id": id_} for id_ in ungrouped],
        }
    }


def _assert_mutation(graphql, operation, expected):
    _, name, query, variables = graphql.call_args.args
    assert name == "Web_" + operation
    assert f"mutation {name}($input: {operation}Input!)" in query
    assert f"{operation[0].lower() + operation[1:]}(input: $input)" in query
    assert variables == {"input": expected}


def test_account_notes_in_list_and_detail(session, graphql):
    record = {"id": "a", "notes": "Emergency savings"}
    graphql.side_effect = [{"accounts": [record]}, {"account": record}]
    assert api.list_accounts(session)[0].notes == "Emergency savings"
    detail = api.get_account(session, "a")
    assert detail is not None and detail.notes == "Emergency savings"
    assert all("notes" in call.args[2] for call in graphql.call_args_list)
    assert api.Account.from_api({"id": "other"}).notes is None


@pytest.mark.parametrize("notes", [None, "", "New note"])
def test_update_account_notes(session, graphql, notes):
    saved = "Original" if notes is None else notes
    graphql.return_value = {"updateAccount": {"account": {"id": "a", "notes": saved}}}
    account = api.update_account(session, "a", name="Checking", notes=notes)
    expected = {"id": "a", "name": "Checking"}
    if notes is not None:
        expected["notes"] = notes
    assert graphql.call_args.args[3] == {"input": expected}
    assert "notes" in graphql.call_args.args[2]
    assert account.notes == saved


def test_group_listing_never_initializes_a_layout(session, graphql):
    graphql.side_effect = [
        {"customAccountGrouping": None},
        _layout(
            _group("two", "Savings", 1),
            _group("one", "Cash", 0, "b", "a"),
            ungrouped=["c"],
        ),
    ]
    assert api.list_account_groups(session) == []
    groups = api.list_account_groups(session)
    assert [group.id for group in groups] == ["one", "two"]
    assert groups[0].account_ids == ["b", "a"]
    assert groups[1].account_ids == []
    assert all(
        call.args[2].strip().startswith("query ") for call in graphql.call_args_list
    )


def test_history_keeps_ungrouped_balances_and_filters_by_id(session, graphql):
    graphql.return_value = {
        "snapshotsByCustomAccountGroup": [
            {"customAccountGroupId": "debt", "month": "2026-01-01", "balance": -10},
            {"customAccountGroupId": None, "month": "2026-01-01", "balance": 0},
        ]
    }
    points = api.get_account_group_history(session, date(2026, 1, 1))
    assert [(p.group_id, p.balance) for p in points] == [("debt", -10), (None, 0)]
    assert points[0].date == "2026-01-01"
    assert graphql.call_args.args[3]["timeframe"] == "month"
    debt = api.get_account_group_history(
        session,
        "2026-01-01",
        "week",
        group_id="debt",
        filters=api.AccountFilter(account_ids=["loan"]),
    )
    assert debt == points[:1]
    assert graphql.call_args.args[3] == {
        "startDate": "2026-01-01",
        "timeframe": "week",
        "filters": {"ids": ["loan"]},
    }


def test_create_group_skips_seeded_groups(session, graphql):
    graphql.side_effect = [
        {"customAccountGrouping": None},
        {
            "createCustomAccountGroup": {
                **_layout(_group("seed", "Cash", 0, "a"), _group("new", "Cash", 1)),
                "seededGroups": [{"groupId": "seed"}],
            }
        },
    ]
    created = api.create_account_group(session, "Cash")
    assert created.id == "new"
    assert "seededGroups" in graphql.call_args.args[2]
    _assert_mutation(graphql, "CreateCustomAccountGroup", {"name": "Cash"})


def test_create_group_uses_new_id_not_position(session, graphql):
    group = _group("old", "Cash", 1, "checking")
    graphql.side_effect = [
        _layout(group),
        {"createCustomAccountGroup": _layout(group, _group("new", "Savings", 0))},
    ]
    assert api.create_account_group(session, "Savings").id == "new"


def test_rename_and_delete_only_the_group(session, graphql):
    graphql.return_value = {
        "renameCustomAccountGroup": _layout(_group("group", "New", 1, "account"))
    }
    renamed = api.rename_account_group(session, "group", "New")
    assert renamed.name == "New" and renamed.account_ids == ["account"]
    _assert_mutation(
        graphql, "RenameCustomAccountGroup", {"id": "group", "name": "New"}
    )

    graphql.return_value = {"deleteCustomAccountGroup": _layout(ungrouped=["account"])}
    assert api.delete_account_group(session, "group") is True
    _assert_mutation(graphql, "DeleteCustomAccountGroup", {"id": "group"})
    assert graphql.call_count == 2


def test_move_appends_without_counting_account_twice(session, graphql):
    graphql.side_effect = [
        _layout(_group("g", "Cash", 0, "a", "b")),
        {"moveAccountInCustomGrouping": _layout(_group("g", "Cash", 0, "b", "a"))},
    ]
    groups = api.move_account_to_group(session, "a", "g")
    assert groups[0].account_ids == ["b", "a"]
    _assert_mutation(
        graphql,
        "MoveAccountInCustomGrouping",
        {"accountId": "a", "groupId": "g", "position": 1},
    )


def test_ungroup_sends_explicit_null_and_zero_position(session, graphql):
    graphql.side_effect = [
        _layout(_group("g", "Cash", 0, "a")),
        {"moveAccountInCustomGrouping": _layout(ungrouped=["a"])},
    ]
    assert api.move_account_to_group(session, "a", None, position=0) == []
    _assert_mutation(
        graphql,
        "MoveAccountInCustomGrouping",
        {"accountId": "a", "groupId": None, "position": 0},
    )


def test_ungroup_does_not_initialize_custom_layout(session, graphql):
    graphql.return_value = {"customAccountGrouping": None}
    with pytest.raises(api.MonarchError, match="no custom account layout"):
        api.move_account_to_group(session, "a", None, position=0)
    assert graphql.call_count == 1
    assert graphql.call_args.args[1] == "Web_GetCustomAccountLayout"


def test_reorder_groups_returns_new_order(session, graphql):
    graphql.return_value = {
        "reorderCustomAccountGroups": _layout(_group("a", "A", 1), _group("b", "B", 0))
    }
    groups = api.reorder_account_groups(session, ["b", "a"])
    assert [g.id for g in groups] == ["b", "a"]
    _assert_mutation(graphql, "ReorderCustomAccountGroups", {"groupIds": ["b", "a"]})


def test_invalid_group_edits_do_not_send_requests(session, graphql):
    with pytest.raises(ValueError):
        api.create_account_group(session, "  ")
    with pytest.raises(ValueError):
        api.rename_account_group(session, "g", "")
    with pytest.raises(ValueError):
        api.move_account_to_group(session, "a", "g", position=-1)
    with pytest.raises(ValueError):
        api.reorder_account_groups(session, ["g", "g"])
    graphql.assert_not_called()


def test_move_propagates_monarch_group_restrictions(session, graphql):
    graphql.return_value = {
        "moveAccountInCustomGrouping": {
            "errors": [{"message": "Cannot mix assets and liabilities."}],
            "customAccountGrouping": None,
        }
    }
    with pytest.raises(api.MonarchError, match="assets and liabilities"):
        api.move_account_to_group(session, "loan", "checking", position=0)


def test_missing_mutation_layout_does_not_imply_success(session, graphql):
    graphql.return_value = {"deleteCustomAccountGroup": {"customAccountGrouping": {}}}
    with pytest.raises(api.MonarchError, match="account groups"):
        api.delete_account_group(session, "group")
