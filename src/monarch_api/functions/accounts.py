from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from math import isfinite

from monarch_api.functions.common import MonarchError, graphql_request
from monarch_api.types.accounts import (
    Account,
    AccountBalance,
    AccountFilter,
    AccountGroup,
    AccountGroupHistoryPoint,
    AccountHistoryPoint,
    NetWorthBreakdownPoint,
    NetWorthSnapshot,
)
from monarch_api.types.auth import AuthSession
from monarch_api.types.common import JsonDict

ACCOUNT_FIELDS = """
fragment AccountFields on Account {
  id
  displayName
  notes
  displayBalance
  currentBalance
  displayLastUpdatedAt
  syncDisabled
  isHidden
  isAsset
  isLiability
  apr
  interestRate
  minimumPayment
  plannedPayment
  excludeFromDebtPaydown
  hideInBudget
  includeInNetWorth
  isManual
  icon
  logoUrl
  type {
    name
    display
    group
  }
  subtype {
    name
    display
  }
  institution {
    id
    name
    logo
    primaryColor
  }
  ownedByUser {
    id
    displayName
    profilePictureUrl
  }
}
"""

LIST_ACCOUNTS_QUERY = (
    """
query Common_GetAccounts($filters: AccountFilters) {
  accounts(filters: $filters) {
    ...AccountFields
  }
}
"""
    + ACCOUNT_FIELDS
)

GET_ACCOUNT_QUERY = (
    """
query Common_GetAccount($id: UUID!) {
  account(id: $id) {
    ...AccountFields
  }
}
"""
    + ACCOUNT_FIELDS
)

GET_NET_WORTH_PERFORMANCE_QUERY = """
query Common_GetAggregateSnapshots($filters: AggregateSnapshotFilters) {
  aggregateSnapshots(filters: $filters) {
    date
    balance
    assetsBalance
    liabilitiesBalance
  }
}
"""

GET_NET_WORTH_BREAKDOWN_QUERY = """
query Common_GetSnapshotsByAccountType(
  $startDate: Date!
  $timeframe: Timeframe!
  $filters: AccountFilters
) {
  snapshotsByAccountType(
    startDate: $startDate
    timeframe: $timeframe
    filters: $filters
  ) {
    accountType
    month
    balance
  }
  accountTypes {
    name
    group
  }
}
"""

GET_HISTORICAL_BALANCE_QUERY = """
query Common_GetDisplayBalanceAtDate($date: Date!, $filters: AccountFilters) {
  accounts(filters: $filters) {
    id
    displayBalance(date: $date)
    includeInNetWorth
    type {
      name
    }
  }
}
"""

GET_ACCOUNT_HISTORY_QUERY = """
query Common_AccountDetails_getAccount($id: UUID!) {
  snapshots: snapshotsForAccount(accountId: $id) {
    date
    signedBalance
  }
}
"""

ACCOUNT_GROUPING_FIELDS = """
  customAccountGrouping {
    groups {
      id
      name
      position
      accounts {
        id
      }
    }
    ungroupedAccounts {
      id
    }
  }
"""

LIST_ACCOUNT_GROUPS_QUERY = (
    "query Web_GetCustomAccountLayout {\n" + ACCOUNT_GROUPING_FIELDS + "}"
)

GET_ACCOUNT_GROUP_HISTORY_QUERY = """
query Web_GetSnapshotsByCustomAccountGroup(
  $startDate: Date!
  $timeframe: Timeframe!
  $filters: AccountFilters
) {
  snapshotsByCustomAccountGroup(
    startDate: $startDate
    timeframe: $timeframe
    filters: $filters
  ) {
    customAccountGroupId
    month
    balance
  }
}
"""

CREATE_MANUAL_ACCOUNT_MUTATION = """
mutation Web_CreateManualAccount($input: CreateManualAccountMutationInput!) {
  createManualAccount(input: $input) {
    account {
      id
    }
    errors {
      message
      code
    }
  }
}
"""

UPDATE_ACCOUNT_MUTATION = (
    """
mutation Common_UpdateAccount($input: UpdateAccountMutationInput!) {
  updateAccount(input: $input) {
    account {
      ...AccountFields
    }
    errors {
      message
      code
    }
  }
}
"""
    + ACCOUNT_FIELDS
)

DELETE_ACCOUNT_MUTATION = """
mutation Common_DeleteAccount($id: UUID!) {
  deleteAccount(id: $id) {
    deleted
    errors {
      message
      code
    }
  }
}
"""


def list_accounts(
    session: AuthSession,
    *,
    filters: AccountFilter | None = None,
) -> list[Account]:
    filter_payload = filters.to_api() if filters is not None else {}
    data = graphql_request(
        session,
        "Common_GetAccounts",
        LIST_ACCOUNTS_QUERY,
        {"filters": filter_payload},
    )
    accounts = data.get("accounts")
    if not isinstance(accounts, list):
        return []
    return [Account.from_api(account) for account in accounts if isinstance(account, dict)]


def get_account(session: AuthSession, account_id: str) -> Account | None:
    data = graphql_request(
        session,
        "Common_GetAccount",
        GET_ACCOUNT_QUERY,
        {"id": account_id},
    )
    account = data.get("account")
    if not isinstance(account, dict):
        return None
    return Account.from_api(account)


def get_net_worth_performance(
    session: AuthSession,
    *,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
    filters: AccountFilter | None = None,
    use_adaptive_granularity: bool | None = None,
) -> list[NetWorthSnapshot]:
    filter_payload: JsonDict = {
        "startDate": _date_value(start_date),
        "endDate": _date_value(end_date),
        "accountFilters": filters.to_api() if filters is not None else None,
        "useAdaptiveGranularity": use_adaptive_granularity,
    }
    data = graphql_request(
        session,
        "Common_GetAggregateSnapshots",
        GET_NET_WORTH_PERFORMANCE_QUERY,
        {"filters": _clean(filter_payload)},
    )
    snapshots = data.get("aggregateSnapshots")
    if not isinstance(snapshots, list):
        return []
    return [
        NetWorthSnapshot.from_api(snapshot)
        for snapshot in snapshots
        if isinstance(snapshot, dict)
    ]


def get_net_worth_breakdown(
    session: AuthSession,
    start_date: date | str,
    timeframe: str,
    *,
    filters: AccountFilter | None = None,
) -> list[NetWorthBreakdownPoint]:
    data = graphql_request(
        session,
        "Common_GetSnapshotsByAccountType",
        GET_NET_WORTH_BREAKDOWN_QUERY,
        {
            "startDate": _date_value(start_date),
            "timeframe": timeframe,
            "filters": filters.to_api() if filters is not None else {},
        },
    )
    account_groups = _account_type_groups(data.get("accountTypes"))
    snapshots = data.get("snapshotsByAccountType")
    if not isinstance(snapshots, list):
        return []
    return [
        NetWorthBreakdownPoint.from_api(
            snapshot,
            account_group=account_groups.get(str(snapshot.get("accountType"))),
        )
        for snapshot in snapshots
        if isinstance(snapshot, dict)
    ]


def get_historical_balances(
    session: AuthSession,
    balance_date: date | str,
    *,
    filters: AccountFilter | None = None,
) -> list[AccountBalance]:
    data = graphql_request(
        session,
        "Common_GetDisplayBalanceAtDate",
        GET_HISTORICAL_BALANCE_QUERY,
        {
            "date": _date_value(balance_date),
            "filters": filters.to_api() if filters is not None else {},
        },
    )
    accounts = data.get("accounts")
    if not isinstance(accounts, list):
        return []
    return [
        AccountBalance.from_api(account)
        for account in accounts
        if isinstance(account, dict)
    ]


def get_account_history(
    session: AuthSession,
    account_id: str,
) -> list[AccountHistoryPoint]:
    data = graphql_request(
        session,
        "Common_AccountDetails_getAccount",
        GET_ACCOUNT_HISTORY_QUERY,
        {"id": account_id},
    )
    snapshots = data.get("snapshots")
    if not isinstance(snapshots, list):
        return []
    return [
        AccountHistoryPoint.from_api(snapshot, account_id=account_id)
        for snapshot in snapshots
        if isinstance(snapshot, dict)
    ]


def list_account_groups(session: AuthSession) -> list[AccountGroup]:
    """Return saved custom groups in display order, without creating a layout."""
    return _account_groups(_get_account_layout(session))


def get_account_group_history(
    session: AuthSession,
    start_date: date | str,
    timeframe: str = "month",
    *,
    group_id: str | None = None,
    filters: AccountFilter | None = None,
) -> list[AccountGroupHistoryPoint]:
    """Return custom group balances, including ungrouped points when unfiltered."""
    data = graphql_request(
        session,
        "Web_GetSnapshotsByCustomAccountGroup",
        GET_ACCOUNT_GROUP_HISTORY_QUERY,
        {
            "startDate": _date_value(start_date),
            "timeframe": timeframe,
            "filters": filters.to_api() if filters is not None else {},
        },
    )
    snapshots = data.get("snapshotsByCustomAccountGroup")
    if not isinstance(snapshots, list):
        return []
    points = [
        AccountGroupHistoryPoint.from_api(snapshot)
        for snapshot in snapshots
        if isinstance(snapshot, dict)
    ]
    if group_id is None:
        return points
    return [point for point in points if point.group_id == group_id]


def _account_type_groups(account_types: object) -> dict[str, str]:
    if not isinstance(account_types, list):
        return {}
    return {
        str(account_type["name"]): str(account_type["group"])
        for account_type in account_types
        if isinstance(account_type, dict)
        and account_type.get("name") is not None
        and account_type.get("group") is not None
    }


def create_manual_account(
    session: AuthSession,
    *,
    name: str,
    type: str,
    subtype: str,
    balance: float | None = None,
    include_in_net_worth: bool = True,
    owner_user_id: str | None = None,
) -> str:
    data = graphql_request(
        session,
        "Web_CreateManualAccount",
        CREATE_MANUAL_ACCOUNT_MUTATION,
        {
            "input": _clean(
                {
                    "name": name,
                    "type": type,
                    "subtype": subtype,
                    "currentBalance": balance,
                    "displayBalance": balance,
                    "includeInNetWorth": include_in_net_worth,
                    "ownerUserId": owner_user_id,
                }
            )
        },
    )
    payload = _payload(data, "createManualAccount")
    _raise_payload_errors(payload)
    created_account = payload.get("account")
    if not isinstance(created_account, dict) or not created_account.get("id"):
        raise MonarchError("Monarch did not return the created account id.")
    return str(created_account["id"])


def update_account(
    session: AuthSession,
    account_id: str,
    *,
    name: str | None = None,
    notes: str | None = None,
    type: str | None = None,
    subtype: str | None = None,
    balance: float | None = None,
    include_in_net_worth: bool | None = None,
    hide_from_list: bool | None = None,
    hide_transactions_from_reports: bool | None = None,
    owner_user_id: str | None = None,
    deactivated_at: date | str | None = None,
    apr: float | None = None,
    interest_rate: float | None = None,
    minimum_payment: float | None = None,
    planned_payment: float | None = None,
    exclude_from_debt_paydown: bool | None = None,
    skip_paydown_budget: bool | None = None,
) -> Account:
    for value in (apr, interest_rate, minimum_payment, planned_payment):
        if value is not None and (
            isinstance(value, bool) or not isfinite(value) or value < 0
        ):
            raise ValueError("Rates and payments must be finite, non-negative numbers.")
    if any(rate is not None and rate > 1000 for rate in (apr, interest_rate)):
        raise ValueError("Rates must be percentages between 0 and 1000.")
    data = graphql_request(
        session,
        "Common_UpdateAccount",
        UPDATE_ACCOUNT_MUTATION,
        {
            "input": _clean(
                {
                    "id": account_id,
                    "name": name,
                    "notes": notes,
                    "type": type,
                    "subtype": subtype,
                    "currentBalance": balance,
                    "displayBalance": balance,
                    "includeInNetWorth": include_in_net_worth,
                    "hideFromList": hide_from_list,
                    "hideTransactionsFromReports": hide_transactions_from_reports,
                    "ownerUserId": owner_user_id,
                    "deactivatedAt": _date_value(deactivated_at),
                    "apr": apr,
                    "interestRate": interest_rate,
                    "minimumPayment": minimum_payment,
                    "plannedPayment": planned_payment,
                    "excludeFromDebtPaydown": exclude_from_debt_paydown,
                    "hideInBudget": skip_paydown_budget,
                }
            )
        },
    )
    result = _payload(data, "updateAccount")
    _raise_payload_errors(result)
    account = result.get("account")
    if not isinstance(account, dict):
        raise MonarchError("Monarch did not return the updated account.")
    return Account.from_api(account)


def delete_account(session: AuthSession, account_id: str) -> bool:
    data = graphql_request(
        session,
        "Common_DeleteAccount",
        DELETE_ACCOUNT_MUTATION,
        {"id": account_id},
    )
    payload = _payload(data, "deleteAccount")
    _raise_payload_errors(payload)
    return bool(payload.get("deleted"))


def create_account_group(session: AuthSession, name: str) -> AccountGroup:
    """Create a group. The first customization can also initialize starter groups."""
    if not name.strip():
        raise ValueError("Account group name cannot be empty.")
    existing = {group.id for group in list_account_groups(session)}
    payload = _change_account_groups(
        session, "CreateCustomAccountGroup", {"name": name}
    )
    # On first use, Monarch can create groups for existing account types too.
    seeded = {str(item["groupId"]) for item in payload.get("seededGroups") or []}
    created = [
        group
        for group in _account_groups(payload["customAccountGrouping"])
        if group.id not in existing and group.id not in seeded
    ]
    if len(created) != 1:
        raise MonarchError("Could not identify the newly created account group.")
    return created[0]


def rename_account_group(
    session: AuthSession, group_id: str, name: str
) -> AccountGroup:
    if not name.strip():
        raise ValueError("Account group name cannot be empty.")
    payload = _change_account_groups(
        session, "RenameCustomAccountGroup", {"id": group_id, "name": name}
    )
    return _find_account_group(payload["customAccountGrouping"], group_id)


def delete_account_group(session: AuthSession, group_id: str) -> bool:
    """Delete a custom group, not its member accounts."""
    payload = _change_account_groups(
        session, "DeleteCustomAccountGroup", {"id": group_id}
    )
    groups = _account_groups(payload["customAccountGrouping"])
    return all(group.id != group_id for group in groups)


def move_account_to_group(
    session: AuthSession,
    account_id: str,
    group_id: str | None,
    *,
    position: int | None = None,
) -> list[AccountGroup]:
    """Move or ungroup an account. Positions are zero-based and default to the end."""
    if position is not None and position < 0:
        raise ValueError("position must be non-negative.")
    if position is None or group_id is None:
        layout = _get_account_layout(session)
        if group_id is None:
            if not layout:
                raise MonarchError("There is no custom account layout to ungroup from.")
            members = _ungrouped_ids(layout)
        else:
            members = _find_account_group(layout, group_id).account_ids
        if position is None:
            position = sum(member != account_id for member in members)

    payload = _change_account_groups(
        session,
        "MoveAccountInCustomGrouping",
        {"accountId": account_id, "groupId": group_id, "position": position},
    )
    layout = payload["customAccountGrouping"]
    groups = _account_groups(layout)
    if group_id is None:
        moved = account_id in _ungrouped_ids(layout)
    else:
        moved = any(g.id == group_id and account_id in g.account_ids for g in groups)
    if not moved:
        raise MonarchError("Monarch did not return the account in its destination.")
    return groups


def reorder_account_groups(
    session: AuthSession, group_ids: Sequence[str]
) -> list[AccountGroup]:
    """Set the display order using the complete list of custom group IDs."""
    if (
        not group_ids
        or isinstance(group_ids, str)
        or len(set(group_ids)) != len(group_ids)
    ):
        raise ValueError("Provide a non-empty sequence of distinct account group IDs.")
    payload = _change_account_groups(
        session, "ReorderCustomAccountGroups", {"groupIds": list(group_ids)}
    )
    return _account_groups(payload["customAccountGrouping"])


def _get_account_layout(session: AuthSession) -> JsonDict:
    data = graphql_request(
        session, "Web_GetCustomAccountLayout", LIST_ACCOUNT_GROUPS_QUERY
    )
    if "customAccountGrouping" in data and data["customAccountGrouping"] is None:
        return {}
    return _account_layout(data)


def _account_layout(data: JsonDict) -> JsonDict:
    layout = _payload(data, "customAccountGrouping")
    if not isinstance(layout.get("groups"), list):
        raise MonarchError("Monarch did not return the account groups.")
    return layout


def _account_groups(layout: JsonDict) -> list[AccountGroup]:
    groups = [AccountGroup.from_api(group) for group in layout.get("groups") or []]
    return sorted(groups, key=lambda group: group.position)


def _find_account_group(layout: JsonDict, group_id: str) -> AccountGroup:
    for group in _account_groups(layout):
        if group.id == group_id:
            return group
    raise MonarchError("Account group not found.")


def _ungrouped_ids(layout: JsonDict) -> list[str]:
    return [str(account["id"]) for account in layout.get("ungroupedAccounts") or []]


def _change_account_groups(
    session: AuthSession, operation: str, input_data: JsonDict
) -> JsonDict:
    # All five operations share the same naming convention and return a full layout.
    field = operation[0].lower() + operation[1:]
    seeded = (
        "seededGroups { groupId }" if operation == "CreateCustomAccountGroup" else ""
    )
    query = f"""
mutation Web_{operation}($input: {operation}Input!) {{
  {field}(input: $input) {{
    {ACCOUNT_GROUPING_FIELDS}
    {seeded}
    errors {{ message }}
  }}
}}
"""
    data = graphql_request(session, f"Web_{operation}", query, {"input": input_data})
    payload = _payload(data, field)
    _raise_payload_errors(payload)
    _account_layout(payload)
    return payload


def _payload(data: JsonDict, key: str) -> JsonDict:
    payload = data.get(key)
    if not isinstance(payload, dict):
        raise MonarchError(f"Monarch response did not include {key}.")
    return payload


def _raise_payload_errors(payload: JsonDict) -> None:
    errors = payload.get("errors")
    if not errors:
        return
    if isinstance(errors, list):
        messages = [
            str(error.get("message") or error)
            for error in errors
            if isinstance(error, dict) or error
        ]
        raise MonarchError("; ".join(messages) or "Monarch request failed.")
    if isinstance(errors, dict):
        raise MonarchError(str(errors.get("message") or errors))
    raise MonarchError(str(errors))


def _clean(data: JsonDict) -> JsonDict:
    return {key: value for key, value in data.items() if value is not None}


def _date_value(value: date | str | None) -> str | None:
    if isinstance(value, date):
        return value.isoformat()
    return value
