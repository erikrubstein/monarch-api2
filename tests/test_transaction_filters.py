from __future__ import annotations

import pytest

from monarch_api import AuthSession, Transaction, TransactionFilter, TransactionSplit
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
