"""The run's cumulative budget: each call reserves its maximum cost first and is settled from its usage."""

from collections import defaultdict
import math
import time
import uuid
from cwc_catalogue.core.locking import exclusive_lock
from cwc_catalogue.core.storage import dump, read

class BudgetStopped(RuntimeError):
    pass

class Budget:
    def __init__(self, run, cap, reserve):
        if not all(math.isfinite(x) and x > 0 for x in [cap, reserve]):
            raise ValueError('Explicit positive budget and per-call reservation required')
        self.path = run / 'cost_ledger.json'
        self.lock = run / '.budget.lock'
        self.cap = cap
        self.reserve_amount = reserve
        # With several workers, a reservation that does not fit while other calls are in flight waits for them to
        # settle (their real cost is usually far below what they hold) instead of failing. The agent sets this
        # when it runs more than one worker; 0 refuses at once, as one worker has nothing to wait for.
        self.patience_s = 0
        self.sleep = time.sleep

    def state(self):
        rows = read(self.path) if self.path.exists() else []
        settled = sum(r.get('reported_cost_usd', 0) for r in rows)
        held = sum(r['reserved_usd'] for r in rows if r['status'] != 'settled')
        return rows, settled, held

    @staticmethod
    def largest_overrun(rows):
        """Largest amount a settled call cost above its reservation (0 when none did)."""
        return max(
            (r['reported_cost_usd'] - r['reserved_usd'] for r in rows if r.get('reservation_exceeded')), default=0.0
        )

    def reserve(self, request_hash, preflight, *, amount=None):
        amount = self.reserve_amount if amount is None else amount
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("Invalid reservation")
        deadline = time.monotonic() + self.patience_s
        while True:
            with exclusive_lock(self.lock):
                rows, spent, held = self.state()
                refusal = self._refusal(rows, spent, held, amount)
                if refusal is None:
                    ident = str(uuid.uuid4())
                    rows.append(
                        dict(
                            attempt_id=ident,
                            request_hash=request_hash,
                            status='reserved',
                            reserved_usd=amount,
                            preflight=preflight,
                            cost_mode=preflight.get('backend', 'model')
                            + ' client-side estimate; not a guaranteed provider billing ceiling',
                        )
                    )
                    dump(self.path, rows)
                    return ident
                # Calls in flight hold their maximum; they settle at their real cost. Wait for them unless the
                # reservation could not fit even if every one of them settled at no cost.
                in_flight = [r for r in rows if r['status'] == 'reserved' and not r.get('outcome')]
                stuck = [r for r in rows if r['status'] != 'settled' and r not in in_flight]  # sent, no reply
                at_best = self._refusal(rows, spent, sum(r['reserved_usd'] for r in stuck), amount, len(stuck))
                if not in_flight or at_best or not self.patience_s or time.monotonic() > deadline:
                    raise BudgetStopped(refusal)
            self.sleep(1)

    def _refusal(self, rows, spent, held, amount, in_flight=None):
        """Why this reservation cannot be made now (None when it can)."""
        if spent + held + amount > self.cap:
            return 'Next reservation cannot fit the authorized cumulative budget'
        # A call that cost more than its reservation can happen again: keep room for one more overrun of
        # that size per call in flight (this one included), or stop before starting it.
        overrun = self.largest_overrun(rows)
        if overrun > 0:
            if in_flight is None:
                in_flight = sum(1 for r in rows if r['status'] != 'settled')
            if spent + held + amount + overrun * (in_flight + 1) > self.cap:
                return (
                    f'A call cost {overrun:.4f} USD more than its reservation; the money left '
                    f'({self.cap - spent - held:.4f} USD) cannot cover this reservation plus another '
                    f'overrun of that size for each of the {in_flight + 1} calls in flight'
                )
        return None

    def settle(self, ident, result):
        cost = result.get('total_cost_usd')
        if not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
            return  # No reliable usage receipt: keep the full reservation.
        with exclusive_lock(self.lock):
            rows, _, _ = self.state()
            row = next(r for r in rows if r['attempt_id'] == ident)
            row.update(
                status='settled',
                reported_cost_usd=cost,
                usage=result.get('usage'),
                model_usage=result.get('modelUsage'),
                reservation_exceeded=cost > row['reserved_usd'],
            )
            dump(self.path, rows)

    def release_unused(self, ident, reason):
        with exclusive_lock(self.lock):
            rows, _, _ = self.state()
            row = next(r for r in rows if r['attempt_id'] == ident)
            if row['status'] == 'reserved':
                row.update(status='settled', reported_cost_usd=0, usage=None, reason=reason)
                dump(self.path, rows)

    def mark_sent_without_reply(self, ident, reason):
        """The request was sent but no reply came back (timeout, reset): the model may have run and been
        billed, so the reservation stays held for the rest of the run."""
        with exclusive_lock(self.lock):
            rows, _, _ = self.state()
            row = next(r for r in rows if r['attempt_id'] == ident)
            if row['status'] == 'reserved':
                row.update(outcome='sent_without_reply', reason=reason)
                dump(self.path, rows)

    def recover_in_flight(self):
        """Start of a run, under the run's controller lock: a reservation still in flight belongs to a process
        that stopped (hard kill, power loss). Its model call may have run, so it is held as sent without reply
        and released after this run as unverified (release_unverified), never kept reserved for good."""
        with exclusive_lock(self.lock):
            rows, _, _ = self.state()
            stale = [r for r in rows if r['status'] == 'reserved' and not r.get('outcome')]
            for row in stale:
                row.update(outcome='sent_without_reply', reason='process stopped before the call was settled')
            if stale:
                dump(self.path, rows)
        return len(stale)

    def release_unverified(self):
        """End of a run: release what calls sent without a reply still hold, so it does not count against
        --budget-usd for good. Their real cost is unknown (no usage receipt came back); the released amount
        stays in the ledger and in summary() as unverified_reserved_usd, to check on the provider's usage page."""
        with exclusive_lock(self.lock):
            rows, _, _ = self.state()
            changed = False
            for row in rows:
                if row['status'] == 'reserved' and row.get('outcome') == 'sent_without_reply':
                    row.update(
                        status='settled',
                        reported_cost_usd=0,
                        unverified=True,
                        reason=row.get('reason', 'sent without reply') + '; released after the run, usage unknown',
                    )
                    changed = True
            if changed:
                dump(self.path, rows)

    def summary(self):
        rows, spent, held = self.state()
        unverified = [r for r in rows if r.get('unverified')]
        by_task = defaultdict(float)  # which stage the money went to
        for row in rows:
            if row.get('reported_cost_usd') is not None:
                by_task[row['preflight'].get('task', 'not recorded')] += row['reported_cost_usd']
        return dict(
            authorized_cumulative_budget_usd=self.cap,
            reported_cost_usd=spent,
            reported_cost_usd_by_task=dict(by_task),
            outstanding_reservations_usd=held,
            unverified_calls=len(unverified),
            unverified_reserved_usd=sum(r['reserved_usd'] for r in unverified),
            largest_overrun_usd=self.largest_overrun(rows),
            committed_estimate_usd=spent + held,
            headroom_usd=self.cap - spent - held,
            provider_hard_cost_guarantee=False,
        )
