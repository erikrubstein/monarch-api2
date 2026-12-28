from datetime import date
from unittest.mock import Mock

import pytest

import monarch_api as api
from monarch_api.functions import accounts, budget, goals, transactions


@pytest.fixture
def session():
    return api.AuthSession(token="test")


@pytest.fixture(autouse=True)
def graphql(monkeypatch):
    request = Mock()
    for module in (accounts, budget, goals, transactions):
        monkeypatch.setattr(module, "graphql_request", request)
    return request


def _plan_data():
    return {
        "debtProjectionForecastLimit": 100,
        "debtAccounts": [
            {
                "id": "card",
                "displayName": "Credit card",
                "type": {"name": "credit"},
                "displayBalance": -200,
                "apr": 0,
                "minimumPayment": 20,
                "hideInBudget": True,
            },
            {
                "id": "loan",
                "displayName": "Auto",
                "type": {"name": "loan"},
                "interestRate": 5,
                "plannedPayment": 100,
                "hideInBudget": False,
            },
            {"id": "incomplete", "type": {"name": "credit"}},
            {
                "id": "excluded",
                "type": {"name": "loan"},
                "excludeFromDebtPaydown": True,
            },
        ],
        "debtPaydownPlan": {
            "currentDebtPrincipal": 1200,
            "projectedInterest": 25.25,
            "projectedTotal": 1225.25,
            "debtFreeDate": "2027-11-01",
            "adjustedProjectedInterest": 0,
            "adjustedProjectedTotal": 1200,
            "adjustedDebtFreeDate": "2027-01-01",
            "debtAccountProjections": [
                {"account": {"id": "loan"}, "principal": 1000, "projectedTotal": 1000},
                {
                    "account": {"id": "card"},
                    "principal": 200,
                    "projectedInterest": 0,
                    "debtFreeDate": "2027-01-01",
                },
            ],
        },
    }


def test_planned_payments_join_projections_by_account_id(session, graphql):
    graphql.return_value = _plan_data()
    plan = api.get_debt_paydown_plan(session)
    _, name, query, variables = graphql.call_args.args
    assert name == "Common_DebtPaydown" and query.strip().startswith("query ")
    assert variables == {"input": {"debtPaydownMethod": "planned"}}
    assert plan.method is api.DebtPaydownMethod.PLANNED
    assert plan.forecast_limit_years == 100
    assert plan.current_principal == 1200 and plan.projected_total == 1225.25
    assert plan.debt_free_date == "2027-11-01" and plan.interest_saved == 0
    card, loan, incomplete, excluded = plan.accounts
    assert card.name == "Credit card" and card.principal == 200
    assert card.is_projected and card.skip_paydown_budget
    assert card.apr == 0 and card.missing_details == []
    assert loan.projected_total == 1000 and loan.missing_details == []
    assert incomplete.missing_details == ["apr", "minimum_payment"]
    assert not incomplete.is_projected and incomplete.debt_free_date is None
    assert excluded.exclude_from_debt_paydown and not excluded.is_projected
    assert graphql.call_count == 1


@pytest.mark.parametrize("method", [api.DebtPaydownMethod.AVALANCHE, "snowball"])
def test_scenario_read_and_explicit_save(session, graphql, method):
    graphql.side_effect = [
        _plan_data(),
        {"saveDebtPaydownProjectionToBudget": {"success": True}},
    ]
    plan = api.get_debt_paydown_plan(
        session,
        method=method,
        additional_monthly_payment=35,
        additional_one_time_payment=1200,
    )
    expected = {
        "debtPaydownMethod": api.DebtPaydownMethod(method).value,
        "additionalMonthlyPayment": 35,
        "additionalOneTimePayment": 1200,
    }
    assert graphql.call_count == 1 and graphql.call_args.args[3] == {"input": expected}
    assert plan.projected_interest == 0 and plan.interest_saved == 25.25
    assert plan.baseline_total == 1225.25 and plan.projected_total == 1200
    assert plan.baseline_debt_free_date == "2027-11-01"
    assert plan.debt_free_date == "2027-01-01"
    assert api.save_debt_paydown_plan_to_budget(session, plan, account_ids=["loan"])
    _, name, query, variables = graphql.call_args.args
    assert name == "Common_SaveDebtPaydownProjectionToBudget"
    assert "saveDebtPaydownProjectionToBudget(input: $input)" in query
    assert variables == {
        "input": {
            **expected,
            "accountIdsToInclude": ["loan"],
            "accountIdsToExclude": ["card"],
        }
    }


def test_save_only_projected_debts_and_propagate_errors(session, graphql):
    graphql.side_effect = [
        _plan_data(),
        {"saveDebtPaydownProjectionToBudget": {"errors": {"message": "Not available"}}},
    ]
    plan = api.get_debt_paydown_plan(session)
    with pytest.raises(TypeError):
        api.save_debt_paydown_plan_to_budget(session, plan, account_ids="loan")
    for ids in ([], ["excluded"], ["incomplete"], ["unknown"], ["loan", "loan"]):
        with pytest.raises(ValueError):
            api.save_debt_paydown_plan_to_budget(session, plan, account_ids=ids)
    assert graphql.call_count == 1
    with pytest.raises(api.MonarchError, match="Not available"):
        api.save_debt_paydown_plan_to_budget(session, plan)
    assert graphql.call_args.args[3]["input"] == {
        "debtPaydownMethod": "planned",
        "accountIdsToInclude": ["card", "loan"],
        "accountIdsToExclude": [],
    }


def test_no_projection_does_not_imply_zero_interest_or_allow_save(session, graphql):
    graphql.return_value = {
        "debtAccounts": [
            {"id": "loan", "type": {"name": "loan"}, "minimumPayment": 100}
        ],
        "debtPaydownPlan": {
            "projectedInterest": 0,
            "projectedTotal": 0,
            "debtAccountProjections": [],
        },
    }
    plan = api.get_debt_paydown_plan(session)
    assert plan.accounts[0].missing_details == ["interest_rate"]
    assert plan.projected_interest is None and plan.interest_saved is None
    assert plan.projected_total is None and plan.debt_free_date is None
    with pytest.raises(ValueError, match="projection"):
        api.save_debt_paydown_plan_to_budget(session, plan)
    assert graphql.call_count == 1


def test_invalid_inputs_never_reach_monarch(session, graphql):
    with pytest.raises(ValueError):
        api.get_debt_paydown_plan(session, method="unknown")
    with pytest.raises(ValueError):
        api.get_debt_paydown_plan(session, additional_monthly_payment=5)
    with pytest.raises(ValueError):
        api.get_debt_paydown_plan(
            session, method="snowball", additional_one_time_payment=-1
        )
    with pytest.raises(ValueError):
        api.get_debt_paydown_plan(
            session, method="avalanche", additional_monthly_payment=float("inf")
        )
    with pytest.raises(ValueError):
        api.update_account(session, "card", apr=1001)
    with pytest.raises(ValueError):
        api.update_account(session, "loan", minimum_payment=-1)
    with pytest.raises(ValueError):
        api.set_debt_paydown_budget_amount(session, "loan", "2027-01", float("nan"))
    graphql.assert_not_called()


def test_debt_is_not_a_savings_goal_type(session, graphql):
    assert "DEBT" not in api.GoalType.__members__
    with pytest.raises(ValueError, match="get_debt_paydown_plan"):
        api.create_goal(session, name="Car", goal_type="debt")
    with pytest.raises(ValueError, match="get_debt_paydown_plan"):
        api.update_goal(session, "goal", goal_type="debt")
    graphql.assert_not_called()
    goal = api.Goal.from_api({"id": "old", "type": "debt"})
    assert goal.type is None and goal.raw and goal.raw["type"] == "debt"


def test_account_fields_and_independent_flags(session, graphql):
    record = {
        "id": "card",
        "isLiability": True,
        "apr": 0,
        "plannedPayment": 150,
        "minimumPayment": 50,
        "excludeFromDebtPaydown": False,
        "hideInBudget": True,
    }
    graphql.return_value = {"updateAccount": {"account": record}}
    card = api.update_account(
        session,
        "card",
        apr=0,
        minimum_payment=50,
        planned_payment=150,
        exclude_from_debt_paydown=False,
        skip_paydown_budget=True,
    )
    assert card.is_liability and card.apr == 0 and card.minimum_payment == 50
    assert card.planned_payment == 150 and card.skip_paydown_budget
    assert card.exclude_from_debt_paydown is False
    assert graphql.call_args.args[3]["input"] == {
        k: v for k, v in record.items() if k != "isLiability"
    }
    graphql.return_value = {
        "updateAccount": {"account": {"id": "loan", "interestRate": 4.5}}
    }
    loan = api.update_account(
        session, "loan", interest_rate=4.5, skip_paydown_budget=False
    )
    assert loan.interest_rate == 4.5
    assert graphql.call_args.args[3]["input"] == {
        "id": "loan",
        "interestRate": 4.5,
        "hideInBudget": False,
    }


def test_budget_months_partition_account_amounts(session, graphql):
    graphql.return_value = {
        "debtPaydownMonthlyBudgetAmounts": [
            {
                "account": {"id": "loan", "displayName": "Auto"},
                "monthlyAmounts": [
                    {
                        "month": "2027-01-01",
                        "plannedAmount": 150,
                        "actualAmount": 75,
                        "remainingAmount": 75,
                    },
                    {"month": "2027-02-01", "plannedAmount": None, "actualAmount": 0},
                ],
            }
        ]
    }
    jan, feb = api.list_budget_months(session, "2027-01", "2027-02")
    assert graphql.call_count == 1
    assert "debtPaydownMonthlyBudgetAmounts" in graphql.call_args.args[2]
    assert jan.paydown[0].account.id == "loan"
    assert len(jan.paydown[0].amounts) == 1
    amount = jan.paydown[0].amount
    assert amount is not None and amount.planned_amount == 150
    assert amount.actual_amount == amount.remaining_amount == 75
    amount = feb.paydown[0].amount
    assert (
        amount is not None
        and amount.planned_amount is None
        and amount.actual_amount == 0
    )
    assert api.get_budget(session, "2027-02").paydown == feb.paydown
    graphql.return_value = {}
    assert api.get_budget(session, "2027-02").paydown == []


def test_manual_budget_amount_is_not_a_plan_save(session, graphql):
    graphql.return_value = {"setDebtPaydownBudgetAmount": {"success": True}}
    assert api.set_debt_paydown_budget_amount(session, "loan", date(2027, 1, 15), 0)
    _, name, query, variables = graphql.call_args.args
    assert name == "Common_SetDebtPaydownBudgetAmount"
    assert "setDebtPaydownBudgetAmount(input: $input)" in query
    assert variables == {
        "input": {
            "accountId": "loan",
            "amount": 0,
            "month": "2027-01-01",
            "applyToFuture": False,
        }
    }
    graphql.return_value = {
        "setDebtPaydownBudgetAmount": {"errors": [{"message": "Excluded"}]}
    }
    with pytest.raises(api.MonarchError, match="Excluded"):
        api.set_debt_paydown_budget_amount(
            session, "loan", "2027-02", 20, apply_to_future=True
        )
    assert graphql.call_args.args[3]["input"]["applyToFuture"] is True


@pytest.mark.parametrize("link", [True, False, None])
def test_payment_link_is_independent_of_savings_goal(session, graphql, link):
    graphql.return_value = {
        "updateTransaction": {
            "transaction": {
                "id": "t",
                "isLinkedToPaydownBudget": link,
                "savingsGoalEvent": {"goal": {"id": "s"}},
            }
        }
    }
    transaction = api.update_transaction(
        session, "t", notes="memo", linked_to_paydown_budget=link
    )
    assert transaction.linked_to_paydown_budget is link
    assert transaction.goal and transaction.goal.id == "s"
    expected = {"id": "t", "notes": "memo"}
    if link is not None:
        expected["isLinkedToPaydownBudget"] = link
    assert graphql.call_args.args[3]["input"] == expected
    assert graphql.call_count == 1


def _create_payment(session, *, linked=True):
    return api.create_transaction(
        session,
        account_id="card",
        amount=25,
        date="2027-01-01",
        merchant_name="Payment",
        category_id="transfer",
        linked_to_paydown_budget=linked,
    )


def test_payment_creation_checks_account_then_links(session, graphql):
    graphql.side_effect = [
        {"account": {"id": "card", "isLiability": True, "hideInBudget": False}},
        {"createTransaction": {"transaction": {"id": "new"}}},
        {"getTransaction": {"id": "new", "isLinkedToPaydownBudget": False}},
        {
            "updateTransaction": {
                "transaction": {"id": "new", "isLinkedToPaydownBudget": True}
            }
        },
    ]
    assert _create_payment(session).linked_to_paydown_budget
    check, create, _, link = graphql.call_args_list
    assert check.args[2].strip().startswith("query ")
    assert "isLinkedToPaydownBudget" not in create.args[3]["input"]
    assert link.args[3]["input"] == {"id": "new", "isLinkedToPaydownBudget": True}


def test_unlinked_creation_avoids_redundant_write(session, graphql):
    graphql.side_effect = [
        {"createTransaction": {"transaction": {"id": "new"}}},
        {"getTransaction": {"id": "new", "isLinkedToPaydownBudget": False}},
    ]
    assert _create_payment(session, linked=False).linked_to_paydown_budget is False
    assert graphql.call_count == 2


def test_invalid_account_stops_create_and_partial_failure_reports_id(session, graphql):
    graphql.return_value = {
        "account": {"id": "card", "isLiability": True, "hideInBudget": True}
    }
    with pytest.raises(api.MonarchError, match="liability"):
        _create_payment(session)
    assert graphql.call_count == 1
    graphql.side_effect = [
        {"account": {"id": "card", "isLiability": True, "hideInBudget": False}},
        {"createTransaction": {"transaction": {"id": "new"}}},
        {"getTransaction": {"id": "new", "isLinkedToPaydownBudget": False}},
        {"updateTransaction": {"errors": [{"message": "Not eligible"}]}},
    ]
    with pytest.raises(api.MonarchError, match="new was created"):
        _create_payment(session)


def test_move_to_liability_before_linking(session, graphql):
    graphql.side_effect = [
        {"getTransaction": {"id": "t", "account": {"id": "old"}}},
        {"account": {"id": "card", "isLiability": True, "hideInBudget": False}},
        {"moveTransactions": {"numTransactionsMoved": 1}},
        {
            "updateTransaction": {
                "transaction": {"id": "t", "isLinkedToPaydownBudget": True}
            }
        },
    ]
    api.update_transaction(
        session, "t", account_id="card", linked_to_paydown_budget=True
    )
    move, link = graphql.call_args_list[-2:]
    assert move.args[3]["input"]["toAccountId"] == "card"
    assert link.args[3]["input"] == {"id": "t", "isLinkedToPaydownBudget": True}
