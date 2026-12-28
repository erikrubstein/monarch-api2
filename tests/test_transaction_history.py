from __future__ import annotations

import pytest

from monarch_api import (
    AuthSession,
    MonarchError,
    TransactionChange,
    get_transaction_history,
)
from monarch_api.functions import transactions


def test_get_transaction_history(monkeypatch) -> None:
    created = {
        "id": "event-1",
        "occurredAt": "2026-09-01T10:00:00+00:00",
        "kind": "marker",
        "subtype": "transaction_created",
        "actor": {"type": "CREDENTIAL_SYNC", "id": None},
    }
    changed = {
        "id": "event-2",
        "occurredAt": "2026-09-02T10:00:00+00:00",
        "kind": "value_change",
        "subtype": "category_changed",
        "actor": {"type": "USER", "id": "actor-1", "name": "Alex"},
        "before": {"label": "Shopping"},
        "after": {"label": "Groceries"},
    }

    def fake_request(session, operation_name, query, variables):
        assert "activityLog" in query
        assert variables == {"id": "tx-1", "redirectPosted": False}
        return {"getTransaction": {"activityLog": [created, changed]}}

    monkeypatch.setattr(transactions, "graphql_request", fake_request)
    first, second = get_transaction_history(
        AuthSession(token="test"), "tx-1", redirect_posted=False
    )
    assert first.event == "transaction_created"
    assert first.actor_type == "CREDENTIAL_SYNC"
    assert first.user is first.field is first.new_value is None
    assert second.id == "event-2"
    assert second.timestamp == changed["occurredAt"]
    assert second.user is not None and second.user.display_name == "Alex"
    assert second.field == "category"
    assert second.old_value == "Shopping"
    assert second.new_value == "Groceries"
    assert second.raw == changed
    assert "activityLog" not in transactions.LIST_TRANSACTIONS_QUERY


def test_transaction_history_tag_changes_are_deltas() -> None:
    change = TransactionChange.from_api(
        {
            "id": "event-3",
            "occurredAt": "2026-09-03T12:00:00+00:00",
            "kind": "tags_changed",
            "subtype": "tags_changed",
            "added": [{"label": "Home"}, {"label": "Project"}],
            "removed": [{"label": "Pending"}],
        }
    )
    assert change.field == "tags"
    assert change.added_tags == ["Home", "Project"]
    assert change.removed_tags == ["Pending"]
    assert change.old_value is change.new_value is None


@pytest.mark.parametrize(
    ("event", "before", "after"),
    [("goal_linked", None, "Vacation"), ("goal_unlinked", "Vacation", None)],
)
def test_transaction_history_single_value(event, before, after) -> None:
    change = TransactionChange.from_api(
        {
            "id": "event-4",
            "occurredAt": "2026-09-04T12:00:00+00:00",
            "kind": "single_value",
            "subtype": event,
            "value": {"label": "Vacation"},
        }
    )
    assert change.field == "goal"
    assert change.old_value == before
    assert change.new_value == after


def test_empty_history_and_missing_transaction(monkeypatch) -> None:
    def fake_request(session, operation_name, query, variables):
        assert variables["redirectPosted"] is True
        if variables["id"] == "missing":
            return {"getTransaction": None}
        return {"getTransaction": {"activityLog": []}}

    monkeypatch.setattr(transactions, "graphql_request", fake_request)
    session = AuthSession(token="test")
    assert get_transaction_history(session, "tx-1") == []
    with pytest.raises(MonarchError, match="not found"):
        get_transaction_history(session, "missing")
