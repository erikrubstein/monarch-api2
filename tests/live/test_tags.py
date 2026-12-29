import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def tags(session):
    return api.list_tags(session, limit=10, include_transaction_count=True)


def test_list_tags(tags):
    check_records(tags, api.Tag)
    assert len(tags) <= 10
    assert all(
        t.transaction_count is not None and t.transaction_count >= 0 for t in tags
    )


def test_get_tag(session, tags):
    tag = sample(tags, "tag")
    check_detail(api.get_tag(session, tag.id), api.Tag, tag.id)
