"""Test-only HTTP guard. Only these exact client documents may reach Monarch."""

import json
from functools import cache

import httpx
from graphql import (
    FieldNode,
    FragmentDefinitionNode,
    FragmentSpreadNode,
    OperationDefinitionNode,
    OperationType,
    parse,
    value_from_ast_untyped,
)

from monarch_api.functions import (
    accounts,
    budget,
    cashflow,
    categories,
    goals,
    household,
    investments,
    merchants,
    receipts,
    recurring,
    recurring_legacy,
    reports,
    tags,
    transactions,
)

READS = frozenset(
    {
        accounts.LIST_ACCOUNTS_QUERY,
        accounts.GET_ACCOUNT_QUERY,
        accounts.GET_ACCOUNT_HISTORY_QUERY,
        accounts.GET_HISTORICAL_BALANCE_QUERY,
        accounts.GET_NET_WORTH_BREAKDOWN_QUERY,
        accounts.GET_NET_WORTH_PERFORMANCE_QUERY,
        accounts.LIST_ACCOUNT_GROUPS_QUERY,
        accounts.GET_ACCOUNT_GROUP_HISTORY_QUERY,
        budget.GET_BUDGET_QUERY,
        budget.GET_BUDGET_SETTINGS_QUERY,
        budget.GET_FLEX_ROLLOVER_SETTINGS_QUERY,
        cashflow.CASHFLOW_ENTITY_QUERY,
        cashflow.CASHFLOW_TIMEFRAME_QUERY,
        categories.LIST_CATEGORIES_QUERY,
        categories.LIST_CATEGORY_GROUPS_QUERY,
        categories.GET_CATEGORY_QUERY,
        categories.GET_CATEGORY_GROUP_QUERY,
        categories.GET_CATEGORY_CATALOG_QUERY,
        goals.LIST_GOALS_QUERY,
        goals.GET_GOAL_QUERY,
        goals.LIST_GOAL_EVENTS_QUERY,
        goals.GET_GOAL_BUDGET_AMOUNTS_QUERY,
        goals.DEBT_PAYDOWN_QUERY,
        household.GET_CURRENT_USER_QUERY,
        household.GET_HOUSEHOLD_QUERY,
        household.LIST_HOUSEHOLD_MEMBERS_QUERY,
        household.GET_HOUSEHOLD_PREFERENCES_QUERY,
        investments.LIST_INVESTMENT_ACCOUNTS_QUERY,
        investments.GET_PORTFOLIO_QUERY,
        investments.LIST_HOLDINGS_QUERY,
        investments.GET_HOLDING_PERFORMANCE_QUERY,
        investments.SEARCH_SECURITIES_QUERY,
        investments.GET_SECURITY_QUERY,
        merchants.LIST_MERCHANTS_QUERY,
        merchants.GET_MERCHANT_QUERY,
        receipts.LIST_RECEIPTS_QUERY,
        receipts.GET_RECEIPT_QUERY,
        receipts.GET_RECEIPT_SETTINGS_QUERY,
        recurring.LIST_RECURRING_STREAMS_QUERY,
        recurring.GET_RECURRING_STREAM_QUERY,
        recurring.LIST_RECURRING_TRANSACTIONS_QUERY,
        recurring.RECURRING_SUMMARY_QUERY,
        recurring_legacy.LIST_RECURRING_STREAMS_QUERY,
        recurring_legacy.LIST_STREAM_SETTINGS_QUERY,
        recurring_legacy.LIST_RECURRING_OCCURRENCES_QUERY,
        recurring_legacy.RECURRING_SUMMARY_QUERY,
        reports.REPORT_DATA_QUERY,
        reports.LIST_SAVED_REPORTS_QUERY,
        tags.LIST_TAGS_QUERY,
        transactions.LIST_TRANSACTIONS_QUERY,
        transactions.GET_TRANSACTION_QUERY,
        transactions.GET_TRANSACTION_HISTORY_QUERY,
        transactions.GET_TRANSACTION_SPLITS_QUERY,
        transactions.GET_TRANSACTION_ATTACHMENT_QUERY,
    }
)

# The client intentionally tolerates absent list data in many parsers. Check the
# wire shape before a changed response can quietly turn into an empty result.
ROOT_LISTS = {
    "accounts",
    "aggregateSnapshots",
    "aggregates",
    "categories",
    "categoryGroups",
    "debtAccounts",
    "debtPaydownMonthlyBudgetAmounts",
    "householdTransactionTags",
    "merchants",
    "recurrenceGroupsForPeriod",
    "recurringTransactionItems",
    "recurringTransactionStreams",
    "reportConfigurations",
    "reports",
    "savingsGoals",
    "securities",
    "securityHistoricalPerformance",
    "snapshotsByAccountType",
    "snapshotsByCustomAccountGroup",
    "snapshotsForAccount",
}


class Incompatible(Exception):
    """Safe diagnostic containing only client-side names, never response values."""


class Unavailable(Exception):
    """Stop the run on a session, network, or service problem."""


@cache
def read_operation(document):
    definitions = parse(document).definitions
    operations = [d for d in definitions if isinstance(d, OperationDefinitionNode)]
    if len(operations) != 1 or operations[0].operation != OperationType.QUERY:
        raise Incompatible("Blocked non-query or multi-operation document")
    fragments = {
        d.name.value: d for d in definitions if isinstance(d, FragmentDefinitionNode)
    }
    return operations[0], fragments


def approve(request):
    if (
        request.method != "POST"
        or request.url != httpx.URL("https://api.monarch.com/graphql")
        or request.headers.get("content-type") != "application/json"
    ):
        raise Incompatible("Blocked non-GraphQL request")
    try:
        body = json.loads(request.content)
    except (ValueError, httpx.RequestNotRead):
        raise Incompatible("Blocked invalid request body") from None
    if (
        not isinstance(body, dict)
        or body.keys() != {"query", "operationName", "variables"}
        or not isinstance(body["variables"], dict)
        or not isinstance(body["query"], str)
        or body["query"] not in READS
    ):
        raise Incompatible("Blocked unapproved GraphQL request")
    operation, fragments = read_operation(body["query"])
    if not operation.name or operation.name.value != body["operationName"]:
        raise Incompatible("Blocked mismatched GraphQL operation")
    return operation, fragments, body["variables"]


def check_fields(value, selection, fragments, variables, path):
    # Nullable fields and empty lists are valid. Missing selected keys are not.
    if value is None:
        return
    if isinstance(value, list):
        for row in value:
            check_fields(row, selection, fragments, variables, path)
        return
    if not isinstance(value, dict):
        raise Incompatible(f"Expected object at {path}")
    for field in selection.selections:
        if any(
            d.name.value == "include"
            and not value_from_ast_untyped(d.arguments[0].value, variables)
            for d in field.directives or ()
        ):
            continue
        if isinstance(field, FragmentSpreadNode):
            fragment = fragments[field.name.value]
            check_fields(value, fragment.selection_set, fragments, variables, path)
        elif isinstance(field, FieldNode):
            key = (field.alias or field.name).value
            if key not in value:
                raise Incompatible(f"Missing response field {path}.{key}")
            expects_rows = key == "results" or (
                "." not in path and field.name.value in ROOT_LISTS
            )
            if expects_rows and (
                not isinstance(value[key], list)
                or not all(isinstance(row, dict) for row in value[key])
            ):
                raise Incompatible(f"Expected list of records at {path}.{key}")
            if field.selection_set:
                check_fields(
                    value[key],
                    field.selection_set,
                    fragments,
                    variables,
                    f"{path}.{key}",
                )


def check_response(response, operation, fragments, variables):
    status = response.status_code
    if status in (401, 403):
        raise Unavailable("Session rejected. Check your saved session.")
    if status in (408, 429) or status >= 500:
        raise Unavailable(f"Monarch unavailable (HTTP {status})")
    name = operation.name.value
    if not response.is_success:
        raise Incompatible(f"{name}: HTTP {status}")
    try:
        body = response.json()
    except ValueError:
        raise Incompatible(f"{name}: expected JSON") from None
    if not isinstance(body, dict):
        raise Incompatible(f"{name}: expected GraphQL response")
    if body.get("errors"):
        errors = str(body["errors"]).lower()
        if any(
            s in errors
            for s in (
                "unauthenticated",
                "not authenticated",
                "invalid token",
                "not logged in",
                "authentication required",
                "token expired",
            )
        ):
            raise Unavailable("Session rejected. Check your saved session.")
        if "rate_limit" in errors or "too many requests" in errors:
            raise Unavailable("Monarch rate limit reached")
        raise Incompatible(f"{name}: GraphQL error")
    if not isinstance(body.get("data"), dict):
        raise Incompatible(f"{name}: missing GraphQL data")
    check_fields(body["data"], operation.selection_set, fragments, variables, name)


def install_guard(patch):
    send = httpx.HTTPTransport.handle_request

    def guarded(transport, request):
        approved = approve(request)
        try:
            response = send(transport, request)
            try:
                response.read()
                check_response(response, *approved)
            finally:
                response.close()
            return response
        except httpx.TransportError:
            raise Unavailable("Could not reach Monarch") from None

    async def block_async(*args, **kwargs):
        raise Incompatible("Blocked async request")

    patch.setattr(httpx.HTTPTransport, "handle_request", guarded)
    patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", block_async)
