import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def merchants(session):
    return api.list_merchants(session, limit=10)


def test_list_merchants(merchants):
    check_records(merchants, api.Merchant)
    assert len(merchants) <= 10


def test_get_merchant(session, merchants):
    merchant = sample(merchants, "merchant")
    check_detail(api.get_merchant(session, merchant.id), api.Merchant, merchant.id)
