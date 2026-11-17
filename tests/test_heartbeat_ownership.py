"""--workers > 1: a thread's heartbeat renews its own job only (issue #172)."""
import threading
import time

import pytest

from facade_dspy.core import queue as queue_module
from facade_dspy.core.queue import WorkQueue
from facade_dspy.core.storage import read
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file

LOG = []  # ('expect', thread, job) before a backend beats; ('renew', thread, job) for each renewal


@pytest.fixture(autouse=True)
def renewals(monkeypatch):
    LOG.clear()
    original = queue_module.WorkQueue.heartbeat

    def heartbeat(self, job_id, attempt, lease_seconds=300):
        LOG.append(('renew', threading.get_ident(), job_id))
        return original(self, job_id, attempt, lease_seconds)
    monkeypatch.setattr(queue_module.WorkQueue, 'heartbeat', heartbeat)
    yield


def own_job_only():
    """Every renewal is for the job whose call made that thread beat."""
    expected = {}
    for kind, thread, job in LOG:
        if kind == 'expect':
            expected[thread] = job
        elif job != expected.get(thread):
            return False
    return True


class Overlap(FakeBackend):
    """Page 2 (slow) and page 3 (fast) read at the same time. Page 2 beats while page 3 is running,
    then again after page 3 has committed."""
    def __init__(self, calls, run_dir):
        super().__init__(calls)
        self.run_dir = run_dir
        self.slow_started, self.fast_beat, self.slow_beat = threading.Event(), threading.Event(), threading.Event()

    def beat(self, heartbeat, job):
        LOG.append(('expect', threading.get_ident(), job))
        heartbeat()

    def committed(self, job):
        queue = WorkQueue(next(self.run_dir.glob('*/work')))
        try:
            return queue.db.execute('SELECT status FROM jobs WHERE id=?', (job,)).fetchone()[0] == 'completed'
        finally:
            queue.db.close()

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == 'extraction':
            page = read(folder / 'scope.json')['pdf_page']
            job = f'p{page:04}:full:extract'
            if page == 2:
                self.beat(heartbeat, job)
                self.slow_started.set()
                assert self.fast_beat.wait(30)
                self.beat(heartbeat, job)          # page 3 is still running here
                self.slow_beat.set()
                deadline = time.time() + 30
                while not self.committed('p0003:full:extract'):
                    assert time.time() < deadline
                    time.sleep(.05)
                self.beat(heartbeat, job)          # page 3 has committed here
            elif page == 3:
                assert self.slow_started.wait(30)
                self.beat(heartbeat, job)
                self.fast_beat.set()
                assert self.slow_beat.wait(30)
            else:
                self.beat(heartbeat, job)
        return super().execute(task, prompt, schema, folder, heartbeat)


def run(tmp_path, backend, workers):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=3)
    return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, workers=workers, pilot_pages=[1],
                                 backend_factory=lambda *_: backend)(pdf_url=pdf.as_uri())


def test_two_workers_one_commits_while_the_other_runs(tmp_path):
    result = run(tmp_path, Overlap([], tmp_path / 'run'), workers=2)
    assert result.coverage['complete_proposal_pages'] == [1, 2, 3]
    queue = WorkQueue(next((tmp_path / 'run').glob('*/work')))
    statuses = [row[0] for row in queue.db.execute("SELECT status FROM jobs WHERE stage='region_extraction'")]
    queue.db.close()
    assert statuses == ['completed'] * 3
    assert any(kind == 'renew' for kind, _, _ in LOG)
    assert own_job_only(), 'a thread renewed a job it was not running'


def test_every_model_call_renews_its_own_job(tmp_path):
    calls = []

    class Beating(FakeBackend):
        def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
            heartbeat()
            return super().execute(task, prompt, schema, folder, heartbeat)
    run(tmp_path, Beating(calls), workers=1)
    assert {'identity', 'extraction', 'review', 'relation_check'} <= set(calls)
    renewals = [entry for entry in LOG if entry[0] == 'renew']
    assert len(renewals) == len(calls), 'every model call renews exactly one lease'


def test_active_job_is_cleared_after_success_failure_and_interrupt(tmp_path):
    queue = WorkQueue(tmp_path / 'work')
    for name in ('ok', 'boom', 'stop'):
        queue.register(name, 'test', name, [], [])
    seen = []
    queue.run('ok', lambda spec: seen.append(queue.active[0]) or {'outputs': []})
    assert seen == ['ok'] and queue.active is None
    with pytest.raises(ValueError):
        queue.run('boom', lambda spec: (_ for _ in ()).throw(ValueError('boom')))
    assert queue.active is None
    with pytest.raises(KeyboardInterrupt):
        queue.run('stop', lambda spec: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert queue.active is None
    queue.db.close()
