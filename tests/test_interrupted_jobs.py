"""A run stopped with Ctrl-C (or killed, or refused by a bad key) resumes in the same --out folder."""

from pathlib import Path

import pytest

from facade_dspy.core.queue import WorkQueue
from facade_dspy.core.tool_protocol import AuthenticationFailure
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file


class StopOnce(FakeBackend):
    """Raises once on the first call of one task, then behaves like the normal fake."""

    def __init__(self, calls, task, error):
        super().__init__(calls)
        self.task, self.error = task, error

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == self.task and self.error is not None:
            error, self.error = self.error, None
            self.calls.append(task)
            raise error
        return super().execute(task, prompt, schema, folder, heartbeat)


def run(tmp_path, backend):
    pdf = tmp_path / 'fixture.pdf'
    if not pdf.exists():  # the same PDF bytes for both runs, so both use the same run folder
        pdf_file(pdf, pages=2)
    return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: backend)(
        pdf_url=pdf.as_uri()
    )


def work(tmp_path):
    folders = list((tmp_path / 'run').glob('*/work'))
    assert len(folders) == 1, folders
    return folders[0]


def jobs(tmp_path, stage):
    queue = WorkQueue(work(tmp_path))
    try:
        return [dict(row) for row in queue.db.execute('SELECT * FROM jobs WHERE stage=?', (stage,))]
    finally:
        queue.db.close()


def last_attempt(tmp_path, job_id):
    queue = WorkQueue(work(tmp_path))
    try:
        return dict(
            queue.db.execute(
                'SELECT * FROM attempts WHERE job_id=? ORDER BY ordinal DESC LIMIT 1', (job_id,)
            ).fetchone()
        )
    finally:
        queue.db.close()


def test_ctrl_c_is_recorded_and_the_page_is_read_on_the_next_run(tmp_path):
    calls = []
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, StopOnce(calls, 'extraction', KeyboardInterrupt()))
    stopped = [j for j in jobs(tmp_path, 'region_extraction') if j['status'] == 'failed']
    assert len(stopped) == 1, 'the interrupted job must not stay running'
    assert '"KeyboardInterrupt"' in last_attempt(tmp_path, stopped[0]['id'])['error']

    run(tmp_path, FakeBackend(calls))
    assert all(j['status'] == 'completed' for j in jobs(tmp_path, 'region_extraction'))


def test_killed_process_lease_expiry_is_retried(tmp_path):
    calls = []
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, StopOnce(calls, 'extraction', KeyboardInterrupt()))
    job = next(j for j in jobs(tmp_path, 'region_extraction') if j['status'] == 'failed')
    # Rewind it to what a hard kill leaves behind: still 'running' with an expired lease.
    queue = WorkQueue(work(tmp_path))
    attempt = last_attempt(tmp_path, job['id'])['id']
    with queue.transaction():
        queue.db.execute("UPDATE attempts SET status='running',error=NULL,finished_at=NULL WHERE id=?", (attempt,))
        queue.db.execute(
            "UPDATE jobs SET status='running',active_attempt=?,lease_until=0 WHERE id=?", (attempt, job['id'])
        )
    queue.db.close()

    run(tmp_path, FakeBackend(calls))
    assert last_attempt(tmp_path, job['id'])['status'] == 'completed'
    assert all(j['status'] == 'completed' for j in jobs(tmp_path, 'region_extraction'))


@pytest.mark.parametrize('error', [KeyboardInterrupt(), AuthenticationFailure('Your API key has been invalidated.')])
def test_identity_job_resumes_after_interrupt_or_rejected_key(tmp_path, error):
    calls = []
    with pytest.raises(type(error)):
        run(tmp_path, StopOnce(calls, 'identity', error))
    result = run(tmp_path, FakeBackend(calls))
    assert Path(result.output_directory).exists()
    assert [j['status'] for j in jobs(tmp_path, 'document_identity')] == ['completed']
