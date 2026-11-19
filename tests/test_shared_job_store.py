"""--workers > 1: the worker threads share one job store; one commits while another is still running."""

import threading
import time

from facade_dspy.core.queue import WorkQueue
from facade_dspy.core.storage import read
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file


class Overlap(FakeBackend):
    """Page 2 (slow) and page 3 (fast) read at the same time; page 2 finishes only after page 3 has
    committed, as the store on disk shows."""

    def __init__(self, calls, run_dir):
        super().__init__(calls)
        self.run_dir = run_dir
        self.slow_started, self.fast_done = threading.Event(), threading.Event()

    def committed(self, job):
        return WorkQueue(next(self.run_dir.glob('*/work'))).status(job) == 'completed'

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == 'extraction':
            page = read(folder / 'scope.json')['pdf_page']
            if page == 2:
                self.slow_started.set()
                deadline = time.time() + 30
                while not self.committed('p0003:full:extract'):
                    assert time.time() < deadline
                    time.sleep(0.05)
            elif page == 3:
                assert self.slow_started.wait(30)
        return super().execute(task, prompt, schema, folder, heartbeat)


def test_two_workers_one_commits_while_the_other_runs(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=3)
    result = FacadeExtractionAgent(
        out=tmp_path / 'run',
        budget_usd=1,
        workers=2,
        pilot_pages=[1],
        backend_factory=lambda *_: Overlap([], tmp_path / 'run'),
    )(pdf_url=pdf.as_uri())
    assert result.coverage['complete_proposal_pages'] == [1, 2, 3]
    queue = WorkQueue(next((tmp_path / 'run').glob('*/work')))
    assert (
        sorted(job['status'] for job in queue.jobs.values() if job['stage'] == 'region_extraction') == ['completed'] * 3
    )
