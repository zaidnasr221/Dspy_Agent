"""Workers share one budget: a reservation that does not fit while other calls are in flight waits for them to
settle at their real cost, and fails only when it cannot fit even then."""

import pytest

from cwc_catalogue.backends.budget import Budget, BudgetStopped

def budget(tmp_path, cap=2.0):
    shared = Budget(tmp_path, cap, 0.5)
    shared.patience_s = 1200  # as the agent sets it for more than one worker
    return shared

def test_a_reservation_waits_for_a_call_in_flight_to_settle(tmp_path):
    shared = budget(tmp_path)
    first = shared.reserve('a', {}, amount=1.5)
    waits = []

    def first_call_finishes(seconds):
        waits.append(seconds)
        shared.settle(first, dict(total_cost_usd=0.4))  # it held 1.5, it cost 0.4

    shared.sleep = first_call_finishes
    shared.reserve('b', {}, amount=1.0)
    assert waits == [1] and shared.summary()['committed_estimate_usd'] == pytest.approx(1.4)

def test_no_call_in_flight_means_the_budget_is_spent(tmp_path):
    shared = budget(tmp_path)
    shared.settle(shared.reserve('a', {}, amount=1.5), dict(total_cost_usd=1.5))
    shared.sleep = lambda seconds: pytest.fail('nothing to wait for')
    with pytest.raises(BudgetStopped, match='cannot fit'):
        shared.reserve('b', {}, amount=1.0)

def test_no_wait_when_it_cannot_fit_even_if_every_call_in_flight_costs_nothing(tmp_path):
    shared = budget(tmp_path)
    sent = shared.reserve('a', {}, amount=1.2)
    shared.mark_sent_without_reply(sent, 'timeout')  # held until the end of the run
    shared.reserve('b', {}, amount=0.5)  # in flight
    shared.sleep = lambda seconds: pytest.fail('waiting cannot help')
    with pytest.raises(BudgetStopped):
        shared.reserve('c', {}, amount=1.0)

def test_waiting_ends_after_its_patience(tmp_path):
    shared = budget(tmp_path)
    shared.reserve('a', {}, amount=1.5)
    shared.patience_s = 0
    shared.sleep = lambda seconds: None
    with pytest.raises(BudgetStopped):
        shared.reserve('b', {}, amount=1.0)

def test_one_worker_refuses_at_once(tmp_path):
    alone = Budget(tmp_path, 2.0, 0.5)
    alone.reserve('a', {}, amount=1.5)
    alone.sleep = lambda seconds: pytest.fail('one worker has nothing to wait for')
    with pytest.raises(BudgetStopped, match='cannot fit'):
        alone.reserve('b', {}, amount=1.0)
