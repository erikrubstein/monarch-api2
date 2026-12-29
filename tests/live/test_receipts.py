import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def page(session):
    return api.list_receipts(session, limit=10)


def test_list_receipts(page):
    assert isinstance(page, api.ReceiptPage)
    check_records(page.receipts, api.Receipt)
    assert len(page.receipts) == min(page.total_count, 10)
    assert all(isinstance(r.source, api.ReceiptSource) for r in page.receipts)
    assert all(isinstance(r.status, api.ReceiptStatus) for r in page.receipts)


def test_get_receipt(session, page):
    receipt = sample(sorted(page.receipts, key=lambda r: not r.is_matched), "receipt")
    detail = check_detail(api.get_receipt(session, receipt.id), api.Receipt, receipt.id)
    assert detail.source == receipt.source
    if detail.order:
        check_records(detail.order.line_items, api.ReceiptLineItem)
    if receipt.is_matched:
        assert detail.transaction_id == receipt.transaction_id


def test_get_receipt_settings(session):
    settings = api.get_receipt_settings(session)
    assert isinstance(settings, api.ReceiptSettings)
    for flag in (settings.auto_categorize, settings.update_transaction_notes):
        assert flag is None or isinstance(flag, bool)
