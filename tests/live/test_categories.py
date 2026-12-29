import pytest

import monarch_api as api

from .checks import check_detail, check_records, sample


@pytest.fixture(scope="module")
def categories(session):
    return api.list_categories(session)


@pytest.fixture(scope="module")
def groups(session):
    return api.list_category_groups(session)


def test_list_categories(categories):
    check_records(categories, api.Category)
    assert all(c.name for c in categories)


def test_list_category_groups(groups):
    check_records(groups, api.CategoryGroup)
    assert all(g.name for g in groups)


def test_get_category_catalog(session, categories, groups):
    catalog = api.get_category_catalog(session)
    assert isinstance(catalog, api.CategoryCatalog)
    assert {c.id for c in catalog.categories} == {c.id for c in categories}
    assert {g.id for g in catalog.groups} == {g.id for g in groups}


def test_get_category(session, categories):
    category = sample(categories, "category")
    check_detail(api.get_category(session, category.id), api.Category, category.id)


def test_get_category_group(session, groups):
    group = sample(groups, "category group")
    check_detail(api.get_category_group(session, group.id), api.CategoryGroup, group.id)
