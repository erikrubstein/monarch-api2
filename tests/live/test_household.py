import pytest

import monarch_api as api

from .checks import check_detail, check_records


@pytest.fixture(scope="module")
def members(session):
    return api.list_household_members(session)


def test_get_current_user(session):
    user = api.get_current_user(session)
    assert isinstance(user, api.UserProfile) and user.id
    if session.user_id:
        assert user.id == str(session.user_id)


def test_get_household(session):
    household = api.get_household(session)
    assert isinstance(household, api.Household) and household.id


def test_list_household_members(members):
    check_records(members, api.HouseholdMember)
    assert members


def test_get_household_member(session, members):
    assert members
    member = members[0]
    detail = check_detail(
        api.get_household_member(session, member.id), api.HouseholdMember, member.id
    )
    assert detail.role == member.role


def test_get_household_preferences(session):
    prefs = api.get_household_preferences(session)
    assert isinstance(prefs, api.HouseholdPreferences) and prefs.id
