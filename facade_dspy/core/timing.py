"""A short timing log: how long each pipeline stage took, printed to the run's log."""

from time import perf_counter


class StageTimer:
    def start(self):
        self.started = perf_counter()

    def call(self, stage, function, *args, **kwargs):
        """function(*args, **kwargs), with its duration logged; its result or exception is unchanged."""
        started = perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            print(f'[timing] {stage}: {perf_counter() - started:.2f}s', flush=True)

    def finish(self, outcome, error_type=None):
        total = perf_counter() - getattr(self, 'started', perf_counter())
        print(f'[timing] total: {total:.2f}s ({outcome}{", " + error_type if error_type else ""})', flush=True)
