"""A call that cost more than its reservation is not ignored: the budget keeps room for another overrun of
that size per call in flight, or stops before starting the next call (#188)."""
import pytest

from facade_dspy.backends.budget import Budget, BudgetStopped


def test_no_overrun_keeps_the_old_behaviour(tmp_path):
    budget = Budget(tmp_path, 1, .25)
    budget.settle(budget.reserve('a', {}), {'total_cost_usd': .25})
    budget.reserve('b', {})
    budget.reserve('c', {})
    budget.reserve('d', {})      # 0.25 spent + 0.5 held + 0.25 = 1.0, exactly the cap
    with pytest.raises(BudgetStopped, match='Next reservation cannot fit'):
        budget.reserve('e', {})
    assert budget.summary()['largest_overrun_usd'] == 0


def test_an_overrun_stops_calls_the_money_left_cannot_cover(tmp_path):
    budget = Budget(tmp_path, 1, .1)
    budget.settle(budget.reserve('a', {}), {'total_cost_usd': .4})      # 0.3 USD over its reservation
    assert budget.summary()['largest_overrun_usd'] == pytest.approx(.3)
    budget.reserve('b', {})          # 0.4 spent + 0.1 + room for one overrun (0.3) = 0.8 <= 1
    with pytest.raises(BudgetStopped, match=r'cost 0\.3000 USD more than its reservation'):
        budget.reserve('c', {})      # 0.4 + 0.1 held + 0.1 + 2 x 0.3 = 1.2 > 1


def test_without_the_overrun_the_same_call_would_start(tmp_path):
    budget = Budget(tmp_path, 1, .1)
    budget.settle(budget.reserve('a', {}), {'total_cost_usd': .1})      # same spend pattern, no overrun
    budget.reserve('b', {})
    budget.reserve('c', {})