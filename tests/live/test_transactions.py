import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def page(session):
    return api.list_transactions(session, limit=50)


@pytest.fixture(scope="module")
def transaction(page):
    return sample(
        sorted(page.transactions, key=lambda t: bool(t.pending)), "transaction"
    )


@pytest.fixture(scope="module")
def with_attachment(session, page):
    for tx in page.transactions:
        if tx.attachments:
            return tx
    filters = api.TransactionFilter(has_attachments=True)
    matches = api.list_transactions(session, filters=filters, limit=5)
    return sample(matches.transactions, "transaction with attachments")


def test_list_transactions(page):
    assert isinstance(page, api.TransactionPage)
    check_records(page.transactions, api.Transaction)
    assert len(page.transactions) == min(50, page.total_count)
    assert all(t.date and isinstance(t.amount, float) for t in page.transactions)


def test_get_transaction(session, transaction):
    detail = check_detail(
        api.get_transaction(session, transaction.id, redirect_posted=False),
        api.Transaction,
        transaction.id,
    )
    if transaction.account:
        assert detail.account and detail.account.id == transaction.account.id


def test_get_transaction_history(session, transaction):
    changes = api.get_transaction_history(session, transaction.id)
    assert all(
        isinstance(c, api.TransactionChange) and c.event and c.timestamp
        for c in changes
    )
    assert [c.timestamp for c in changes] == sorted(c.timestamp for c in changes)


def test_get_transaction_splits(session, page):
    rows = [tx for tx in page.transactions if tx.has_splits or tx.is_split]
    if not rows:
        filters = api.TransactionFilter(is_split=True)
        rows = api.list_transactions(session, filters=filters, limit=5).transactions
    tx = sample(rows, "split transaction")
    parent_id = tx.original_transaction_id or tx.id
    detail = api.get_transaction_splits(session, parent_id)
    assert isinstance(detail, api.TransactionSplitDetails)
    check_detail(detail.transaction, api.Transaction, parent_id)
    check_records(detail.splits, api.TransactionSplit)
    assert detail.splits
    if tx.original_transaction_id:
        assert tx.id in {item.id for item in detail.splits}


def test_list_transaction_attachments(session, with_attachment):
    attachments = api.list_transaction_attachments(session, with_attachment.id)
    check_records(attachments, api.TransactionAttachment)
    assert len(attachments) == with_attachment.attachment_count > 0
    assert {a.id for a in attachments} == {a.id for a in with_attachment.attachments}


def test_get_transaction_attachment(session, with_attachment):
    assert with_attachment.attachments
    attachment = with_attachment.attachments[0]
    detail = check_detail(
        api.get_transaction_attachment(session, attachment.id),
        api.TransactionAttachment,
        attachment.id,
    )
    assert detail.size_bytes == attachment.size_bytes


def test_account_filter(session, page):
    tx = sample((t for t in page.transactions if t.account), "transaction with account")
    filters = api.TransactionFilter(account_ids=[tx.account.id])
    matches = api.list_transactions(session, filters=filters, limit=50)
    assert tx.id in {t.id for t in matches.transactions}
    assert all(
        t.account and t.account.id == tx.account.id for t in matches.transactions
    )


def test_goal_filter(session, page):
    # Discover a positive example independently of the filter under test.
    linked = [t for t in page.transactions if t.goal and not t.is_split]
    if not linked:
        for goal in api.list_goals(session)[:3]:
            events = api.list_goal_events(session, goal.id)
            linked = [
                e.transaction
                for e in events
                if e.transaction and not e.transaction.is_split
            ]
            if linked:
                break
    tx = sample(linked, "goal-linked transaction")
    assert tx.goal
    filters = api.TransactionFilter(
        goal_ids=[tx.goal.id],
        start_date=tx.date,
        end_date=tx.date,
        transaction_visibility=api.TransactionVisibility.ALL,
    )
    matches = api.list_transactions(session, filters=filters)
    assert tx.id in {t.id for t in matches.transactions}
    assert all(t.goal and t.goal.id == tx.goal.id for t in matches.transactions)
    report = api.get_report_data(session, filters=filters)
    assert report.summary.count == matches.total_count
