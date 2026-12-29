# monarch-api2

Unofficial Python client for Monarch Money. It provides a practical,
user-workflow-oriented API for accounts, transactions, receipts, budgets, goals,
recurring activity, reports, cashflow, investments, categories, merchants, tags,
and household settings.

The public API is intentionally not a one-to-one mirror of every Monarch backend
operation. It uses network traffic and webapp behavior to understand what the
backend can do, then exposes Python functions around the tasks a caller is
likely trying to accomplish.

It is not affiliated with Monarch Money.

## Design Approach

The API is built by product area, not by backend endpoint:

- Functions live in `src/monarch_api/functions/`.
- Structured return types live in `src/monarch_api/types/`.
- Public exports are available from `monarch_api`.

Each group owns a clear workflow. Transactions own transaction edits and
attachments. Receipts own uploaded and emailed receipts. Goals own goal records
and goal events. Budget owns monthly budget rows and rollover settings.
Neighboring groups reference shared concepts by id rather than duplicating
behavior.

Some Monarch features are intentionally omitted for now:

- Rules and automation setup.
- Risky bulk/destructive workflows without a clear day-to-day need.
- Provider-specific account connection flows.
- Invitation, subscription, advisor, security, and other account-admin edges.
- Raw recon artifacts and captured network traffic.

## Installation

This project targets Python 3.11+.

From a local checkout:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

From GitHub:

```bash
pip install "git+https://github.com/erikrubstein/monarch-api2.git"
```

## Getting Started

Create and save an authenticated session:

```python
from monarch_api import create_session

session = create_session(
    "you@example.com",
    "your-password",
    session_path="session.json",
)
```

If MFA is required:

```python
from monarch_api import create_session

session = create_session(
    "you@example.com",
    "your-password",
    mfa_code="123456",
    session_path="session.json",
)
```

Load an existing session and call the API:

```python
from monarch_api import load_session, list_accounts, list_transactions

session = load_session("session.json")

accounts = list_accounts(session)
transactions = list_transactions(session, limit=25)
```

Example receipt upload:

```python
from pathlib import Path

from monarch_api import load_session, upload_receipt, get_receipt

session = load_session("session.json")
receipt = upload_receipt(session, Path.home() / "Downloads" / "receipt.png")

# Monarch scans receipts asynchronously. The first result may be in_progress.
parsed = get_receipt(session, receipt.id)
```

## Function Overview

All authenticated functions take `session` as their first argument.

### Auth

- `create_session`
- `save_session`
- `load_session`

### Accounts

- `list_accounts`
- `get_account`
- `get_net_worth_performance`
- `get_net_worth_breakdown`
- `get_historical_balances`
- `get_account_history`
- `create_manual_account`
- `update_account`
- `delete_account`
- `list_account_groups`
- `get_account_group_history`
- `create_account_group`
- `rename_account_group`
- `delete_account_group`
- `move_account_to_group`
- `reorder_account_groups`

`list_accounts` and `get_account` include `Account.notes`. Use
`update_account(session, account_id, notes="Emergency savings")` to edit a
note or `notes=""` to clear it. Omitting `notes` leaves the value unchanged.

For liability accounts, `update_account` accepts `apr` (credit cards) or
`interest_rate` (loans), `minimum_payment`, and `planned_payment`. Rates are
percentages: use `6.5` for 6.5%. The `exclude_from_debt_paydown` and
`skip_paydown_budget` switches control projections and budgeting independently.

Custom groups are separate from the account types in `AccountFilter.groups`.
`list_account_groups(session)` returns saved groups in display order with
their `account_ids`, or an empty list if no layout exists. Creating the first
group can also initialize groups from account types and change the default
Accounts view. A group can contain assets or liabilities, not both.

- `move_account_to_group(session, account_id, group_id)` appends by default.
  Supply a zero-based `position` to place it, or `group_id=None` to ungroup it.
- `reorder_account_groups(session, group_ids)` takes the full display order.
  Deleting a group does not delete its accounts.
- `get_account_group_history(session, start_date, timeframe="month")` returns
  balances by custom group. Points with `group_id=None` represent ungrouped
  accounts. Pass a `group_id` to select one group.

### Transactions

- `list_transactions`
- `get_transaction`
- `get_transaction_history`
- `create_transaction`
- `update_transaction`
- `delete_transaction`
- `get_transaction_splits`
- `update_transaction_splits`
- `unsplit_transaction`
- `list_transaction_attachments`
- `get_transaction_attachment`
- `upload_transaction_attachment`
- `download_transaction_attachment`
- `delete_transaction_attachment`

`list_transactions`, `get_report_data`, and `create_saved_report` share
`TransactionFilter`. For example, to exclude a category and any transactions
tagged as reimbursable:

```python
from monarch_api import TagMatch, TransactionFilter, get_report_data, list_transactions

filters = TransactionFilter(
    exclude_category_ids=[rent_id],
    tag_ids=[reimbursable_id],
    tag_match=TagMatch.NOT_ANY,
    is_pending=False,
)
page = list_transactions(session, filters=filters)
report = get_report_data(session, filters=filters)
```

- Include or exclude accounts, categories, category groups, merchants, goals,
  and owners. For example, use `goal_ids` or `exclude_goal_ids` with IDs from
  `list_goals`, and `owner_user_ids` or `exclude_owner_user_ids` for household
  members. Use `include_jointly_owned` to control joint transactions.
- `TagMatch.ANY` (default) and `ALL` match at least one or every requested
  tag. `NOT_ANY` matches none of them; `NOT_ALL` matches transactions missing
  at least one.
- Setting `needs_review_by_user_id` or `needs_review_unassigned=True` implies
  `needs_review=True` unless you explicitly set it to `False`.
- `synced_from_institution` and `imported_from_csv` are filters, not fields
  returned by Monarch. The corresponding transaction attributes are `None`
  unless filtered. `imported_from_mint` is an alias for `imported_from_csv`.

`get_transaction_history(session, transaction_id)` returns `TransactionChange`
entries oldest first. Each entry identifies the event and timestamp. Edits
can include old and new display values; tag changes list `added_tags` and
`removed_tags`. The optional `user` comes from the activity log, whose actor
IDs can differ from household member IDs.

`Transaction.linked_to_paydown_budget` shows whether a payment counts toward
paydown actuals. Pass `linked_to_paydown_budget=True` to `create_transaction`
or `update_transaction` on the budgeted liability account, not the checking
account. Pass `False` to unlink or omit to leave unchanged. This is separate
from savings goals and needs no `goal_id`. Creation and linking are separate
requests; if linking fails, the error includes the created transaction ID.

### Receipts

- `list_receipts`
- `get_receipt`
- `upload_receipt`
- `delete_receipt`
- `match_receipt`
- `unmatch_receipt`
- `update_receipt`
- `get_receipt_settings`
- `update_receipt_settings`

`list_receipts` returns uploaded and emailed receipts together by default. Use
`ReceiptFilter(source=ReceiptSource.UPLOAD)` or
`ReceiptFilter(source=ReceiptSource.EMAIL)` to select one receipt source.

### Cashflow

- `get_cashflow_summary`
- `get_cashflow_trends`
- `get_cashflow_breakdown`

### Reports

- `get_report_data`
- `list_saved_reports`
- `get_saved_report`
- `create_saved_report`
- `update_saved_report`
- `delete_saved_report`

### Budget

- `get_budget`
- `list_budget_months`
- `get_budget_settings`
- `get_budget_category`
- `get_flex_rollover_settings`
- `set_budget_amount`
- `set_budget_group_amount`
- `set_debt_paydown_budget_amount`
- `set_flex_budget_amount`
- `set_budget_category_variability`
- `set_budget_group_variability`
- `set_budget_category_rollover`
- `set_budget_group_rollover`
- `set_flex_rollover_settings`
- `reset_budget_rollover`
- `create_budget`
- `reset_budget`
- `clear_budget`

`get_budget` and `list_budget_months` expose `budget.paydown`, a list of
`BudgetPaydownRow` objects. Each row pairs an account with its monthly
`BudgetAmount` (planned, actual, and remaining). To set one contribution
without applying a whole plan, use
`set_debt_paydown_budget_amount(session, account_id, "2027-01", 150)`.
Pass `apply_to_future=True` to update later months too.

### Recurring 2.0

A stream represents one subscription, bill, paycheck, or transfer. A merchant
can have several streams. Use the stream's `id` or a linked transaction's
`recurring_id` to select one. The merchant's own `recurring_id` refers to
the original Recurring system.

- `list_recurring_streams`
- `get_recurring_stream`
- `list_recurring_occurrences`
- `list_recurring_transactions`
- `get_recurring_summary`
- `create_recurring_stream`
- `update_recurring_stream`
- `confirm_recurring_stream`
- `remove_recurring_stream`
- `skip_recurring_occurrence`
- `unskip_recurring_occurrence`

```python
from monarch_api import RecurringFilter, list_recurring_occurrences, list_recurring_streams

streams = list_recurring_streams(session, filters=RecurringFilter(needs_review=True))
payments = list_recurring_occurrences(session, "2026-01-01", "2026-01-31")
```

- Occurrences include expected, paid, overdue, and skipped payments. Pass
  `payment.recurring_id` and `payment.scheduled_date` to skip or undo a skip.
  The posted `date` can differ. `list_recurring_transactions` returns only
  linked `Transaction` objects.
- Filter streams, occurrences, and summaries by account, category, merchant,
  owner, frequency, type, or status. The `recurring_ids` and `needs_review`
  filters apply only to streams and occurrences. Summaries include expenses,
  income, credit cards, and transfers.
- Create a stream with a merchant ID, signed `amount` (negative for expenses),
  `next_date`, and either `frequency="monthly"` or a custom cadence such as
  `cadence_unit="week", cadence_interval=6`. Optionally supply a `name` and
  existing `transaction_ids`. After changing frequency, use the returned
  stream's ID, which may be new.
- Confirm a newly detected stream with `confirm_recurring_stream`. Use
  `update_recurring_stream(session, stream_id, is_active=False)` to keep its
  history, or `remove_recurring_stream` to dismiss just that pattern.

### Recurring Legacy

For Monarch's original merchant-based Recurring, import the original functions
and types from `monarch_api.recurring_legacy`. The two APIs are independent.
Neither switches the household's version or migrates data.

```python
from monarch_api import recurring_legacy

filters = recurring_legacy.RecurringFilter(is_completed=False)
streams = recurring_legacy.list_recurring_streams(session, filters=filters)
```

### Goals

- `list_goals`
- `get_goal`
- `create_goal`
- `update_goal`
- `delete_goal`
- `archive_goal`
- `restore_goal`
- `update_goal_priorities`
- `link_goal_account_balance`
- `unlink_goal_account`
- `list_goal_events`
- `contribute_to_goal`
- `withdraw_from_goal`
- `update_goal_event`
- `delete_goal_event`
- `get_goal_budget_amounts`
- `set_goal_budget_amount`
- `get_debt_paydown_plan`
- `save_debt_paydown_plan_to_budget`

Paydown uses liability accounts, not savings goals. The former `GoalType.DEBT`
has been removed. To preview a scenario without changing your budget:

```python
from monarch_api import get_debt_paydown_plan

plan = get_debt_paydown_plan(session, method="avalanche", additional_monthly_payment=50)
print(plan.debt_free_date, plan.baseline_debt_free_date, plan.interest_saved)
for account in plan.accounts:
    print(account.name, account.is_projected, account.missing_details)
```

The default `planned` method uses each account's payments. `avalanche` and
`snowball` support extra monthly and one-time payments (`additional_one_time_payment`).
Accounts without projections remain visible. When none can be projected,
payoff estimates are `None`.

`save_debt_paydown_plan_to_budget(session, plan)` applies the calculator
settings to the budget starting this month. By default it includes every
projected account. Passing `account_ids=[...]` explicitly excludes the other
projected accounts from the budget selection. It does not send payments.

### Investments

- `list_investment_accounts`
- `get_portfolio`
- `list_holdings`
- `get_holding`
- `search_securities`
- `get_security`
- `get_holding_performance`
- `create_manual_holding`
- `update_manual_holding`
- `delete_manual_holding`

### Categories

- `list_categories`
- `list_category_groups`
- `get_category_catalog`
- `get_category`
- `get_category_group`
- `create_category`
- `update_category`
- `remove_category`
- `reactivate_category`
- `reorder_category`
- `create_category_group`
- `update_category_group`
- `delete_category_group`
- `reorder_category_group`

### Merchants

- `list_merchants`
- `get_merchant`
- `update_merchant`
- `delete_merchant`

### Tags

- `list_tags`
- `get_tag`
- `create_tag`
- `update_tag`
- `delete_tag`
- `reorder_tag`

### Household

- `get_household`
- `list_household_members`
- `get_household_member`
- `get_current_user`
- `update_current_user`
- `get_household_preferences`
- `update_household_preferences`

## Compatibility Tests

Install the optional test dependencies from the checkout. Ordinary test runs
are offline; live checks require an explicit `--live` and an existing session.

```bash
pip install -e '.[test]'
python -m pytest -q
python -m pytest tests/live --live -q
python -m pytest tests/live/test_transactions.py --live --session-path session.json -q
```

The default session path is `~/.config/monarch/session.json`. Live checks use
the public read functions, including both Recurring versions. An HTTP guard
allows only the suite's approved GraphQL queries. No login, mutations, file
transfers, or temporary records are needed.

The report groups results by API area. Missing sample data skips dependent
checks. Contract and behavior failures identify the affected test. Session,
connection, and rate-limit errors stop the run. The suite checks existing
reads, not new feature discovery or write compatibility.

## Safety Notes

This is an unofficial client for private backend APIs. Monarch may change
operation names, fields, authentication behavior, or validation rules without
notice.
