from __future__ import annotations

import pytest

from monarch_api import (
    AuthSession,
    SavedReport,
    TagMatch,
    Transaction,
    TransactionFilter,
    TransactionSplit,
)
from monarch_api.functions import reports, transactions


def test_goal_filter_uses_savings_goals() -> None:
    filters = TransactionFilter(goal_ids=["goal-1", "goal-2"])

    assert filters.to_api() == {"savingsGoals": ["goal-1", "goal-2"]}


@pytest.mark.parametrize("model", [Transaction, TransactionSplit])
def test_goal_reference_prefers_the_filterable_savings_goal(model) -> None:
    record = {
        "id": "tx-1",
        "goal": {"id": "legacy"},
        "savingsGoalEvent": {"goal": {"id": "goal-1"}},
    }
    assert model.from_api(record).goal.id == "goal-1"


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (TransactionFilter(), {}),
        (
            TransactionFilter(needs_review_by_user_id="user-1"),
            {"needsReview": True, "needsReviewByUser": "user-1"},
        ),
        (
            TransactionFilter(needs_review_unassigned=True),
            {"needsReview": True, "needsReviewUnassigned": True},
        ),
        (
            TransactionFilter(needs_review_unassigned=False),
            {"needsReviewUnassigned": False},
        ),
        (
            TransactionFilter(needs_review=False, needs_review_by_user_id="user-1"),
            {"needsReview": False, "needsReviewByUser": "user-1"},
        ),
    ],
)
def test_review_filter_defaults(filters, expected) -> None:
    original = filters.needs_review
    assert filters.to_api() == expected
    assert filters.needs_review is original


def test_saved_report_preserves_filters_when_reused(monkeypatch) -> None:
    def fake_graphql_request(session, operation_name, query, variables=None):
        if operation_name == "Web_GetReportConfigurations":
            assert "isUntagged" in query
            assert "savingsGoals" in query
            return {
                "reportConfigurations": [
                    {
                        "id": "report-1",
                        "transactionFilterSet": {
                            "savingsGoals": [{"id": "goal-1"}],
                            "goals": [{"id": "legacy"}],
                            "isUntagged": False,
                            "needsReviewUnassigned": True,
                        },
                    }
                ]
            }
        assert operation_name == "Common_GetReportsData"
        assert variables is not None
        assert variables["filters"] == {
            "savingsGoals": ["goal-1"],
            "isUntagged": False,
            "needsReviewUnassigned": True,
            "needsReview": True,
        }
        return {"reports": [], "aggregates": []}

    monkeypatch.setattr(reports, "graphql_request", fake_graphql_request)
    session = AuthSession(token="test")
    saved = reports.list_saved_reports(session)[0]
    reports.get_report_data(session, filters=saved.filters)


@pytest.mark.parametrize(("synced", "mint"), [(True, False), (False, True)])
def test_transaction_sources_from_filters(monkeypatch, synced, mint) -> None:
    record = {"id": "tx-1", "isManual": False}

    def fake_graphql_request(session, operation_name, query, variables):
        assert variables["filters"] == {
            "syncedFromInstitution": synced,
            "importedFromMint": mint,
        }
        return {"allTransactions": {"totalCount": 1, "results": [record]}}

    monkeypatch.setattr(transactions, "graphql_request", fake_graphql_request)
    session = AuthSession(token="test")
    filters = TransactionFilter(synced_from_institution=synced, imported_from_mint=mint)
    transaction = transactions.list_transactions(session, filters=filters).transactions[0]
    assert transaction.synced_from_institution is synced
    assert transaction.imported_from_mint is mint
    assert transaction.raw == {"id": "tx-1", "isManual": False}


def test_transaction_sources_are_not_guessed_from_manual_status() -> None:
    unknown = Transaction.from_api({"id": "tx-1", "isManual": False})
    assert unknown.synced_from_institution is None
    assert unknown.imported_from_mint is None

    known = Transaction.from_api({"id": "tx-2", "importedFromMint": True})
    assert known.imported_from_mint is True


@pytest.mark.parametrize(
    ("match", "expected"),
    [
        (None, {"tags": ["a", "b"]}),
        (TagMatch.ANY, {"tags": ["a", "b"], "tagMatchMode": "any"}),
        (TagMatch.ALL, {"tags": ["a", "b"], "tagMatchMode": "all"}),
        (TagMatch.NOT_ANY, {"excludeTags": ["a", "b"], "excludeTagMatchMode": "any"}),
        (TagMatch.NOT_ALL, {"excludeTags": ["a", "b"], "excludeTagMatchMode": "all"}),
    ],
)
def test_tag_filter_and_saved_report_round_trip(match, expected) -> None:
    filters = TransactionFilter(tag_ids=["a", "b"], tag_match=match)
    assert filters.to_api() == expected

    excluded = "excludeTags" in expected
    saved = SavedReport.from_api(
        {
            "id": "report-1",
            "transactionFilterSet": {
                "tags": [] if excluded else [{"id": "a"}, {"id": "b"}],
                "excludedTags": [{"id": "a"}, {"id": "b"}] if excluded else [],
                "tagMatchMode": expected.get("tagMatchMode"),
                "excludeTagMatchMode": expected.get("excludeTagMatchMode"),
            },
        }
    )
    assert saved.filters is not None
    assert saved.filters.tag_match is match
    assert saved.filters.to_api() == expected


def test_tag_matching_requires_tags() -> None:
    with pytest.raises(ValueError, match="tag_ids"):
        TransactionFilter(tag_match=TagMatch.ALL).to_api()


def test_exclusions_and_ownership_on_existing_saved_reports(monkeypatch) -> None:
    saved_fields = {
        "excludedAccounts": [{"id": "account"}],
        "excludedCategories": [{"id": "category"}],
        "excludedCategoryGroups": [{"id": "group"}],
        "excludedMerchants": [{"id": "merchant"}],
        "excludedSavingsGoals": [{"id": "goal"}],
        "excludedTags": [{"id": "tag"}],
        "ownershipSet": {
            "excludedUsers": [{"id": "user"}],
            "includeJointlyOwned": False,
        },
        "importedFromMint": True,
    }

    def fake_request(session, operation_name, query, variables=None):
        assert all(key in query for key in saved_fields)
        assert "excludedUsers" in query
        return {
            "reportConfigurations": [
                {"id": "report-1", "transactionFilterSet": saved_fields}
            ]
        }

    monkeypatch.setattr(reports, "graphql_request", fake_request)
    filters = reports.list_saved_reports(AuthSession(token="test"))[0].filters
    assert filters is not None
    assert filters.imported_from_csv is True
    assert filters.to_api() == {
        "excludeAccounts": ["account"],
        "excludeCategories": ["category"],
        "excludeCategoryGroups": ["group"],
        "excludeMerchants": ["merchant"],
        "excludeSavingsGoals": ["goal"],
        "excludeTags": ["tag"],
        "excludeTagMatchMode": "any",
        "ownershipSet": {"excludeUserIds": ["user"], "includeJointlyOwned": False},
        "importedFromMint": True,
    }


def test_owner_and_joint_filters() -> None:
    assert TransactionFilter(owner_user_ids=["user"]).to_api() == {
        "ownershipSet": {"userIds": ["user"]}
    }
    assert TransactionFilter(include_jointly_owned=False).to_api() == {
        "ownershipSet": {"includeJointlyOwned": False}
    }


@pytest.mark.parametrize("value", [True, False])
def test_csv_filter_uses_same_source_as_mint(value) -> None:
    filters = TransactionFilter(imported_from_csv=value)
    assert filters.to_api() == {"importedFromMint": value}
    tx = Transaction.from_api({"id": "tx-1"}, filters=filters)
    assert tx.imported_from_csv is tx.imported_from_mint is value


def test_contradictory_csv_filters_are_rejected() -> None:
    with pytest.raises(ValueError, match="must agree"):
        TransactionFilter(imported_from_mint=False, imported_from_csv=True).to_api()
