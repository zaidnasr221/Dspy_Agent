from pathlib import Path
import pytest
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.core.storage import read
from helpers.pipeline import FakeBackend, pdf_file
from facade_dspy.core.queue import WorkQueue
from facade_dspy.core.tool_protocol import AuthenticationFailure
import threading
import time


def test_extraction_checkpoints_depend_on_the_reading_contract_and_resume_makes_no_calls(tmp_path):
    calls = []
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)

    def run():
        return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
            pdf_url=pdf.as_uri()
        )

    first = run()
    before = list(calls)
    queue = read(Path(first.output_directory) / 'work/queue.json')
    import json

    specs = [json.loads(j['spec']) for j in queue['jobs'] if j['stage'] == 'region_extraction']
    assert specs and all('run:contracts/region_extraction.json' in spec['inputs'] for spec in specs)
    run()
    assert calls == before


def test_mock_requires_explicit_source_and_pages(tmp_path):
    import subprocess
    import sys
    import os

    env = dict(os.environ, FACADE_MOCK_OUT=str(tmp_path / 'mock'))
    env.pop('FACADE_MOCK_PDF', None)
    result = subprocess.run(
        [sys.executable, 'evaluation/mock_alupco_pipeline.py', '--help'], env=env, capture_output=True, text=True
    )
    assert result.returncode == 0 and '--pdf' in result.stdout and '--pages' in result.stdout


def test_a_run_written_by_the_sqlite_queue_is_refused_and_never_read_again(tmp_path):
    """Its readings are kept: replay them with --replay --reuse, or read again in a new --out (#216)."""
    from facade_dspy.core.queue import WorkQueue

    work = tmp_path / 'work'
    work.mkdir()
    (work / 'queue.sqlite').write_bytes(b'')
    with pytest.raises(ValueError, match='earlier SQLite queue.*--replay --reuse'):
        WorkQueue(work)


def test_a_committed_output_is_reused_only_while_its_inputs_and_outputs_are_unchanged(tmp_path):
    """The job store's audit (merged from two tests of that same check): a run folder moved elsewhere
    still audits clean; a changed output or input is found; preserve=True keeps the commit on disk."""
    import shutil

    from facade_dspy.core.queue import WorkQueue
    from facade_dspy.core.storage import dump

    original = tmp_path / 'original'
    dump(original / 'input.json', {'a': 1})
    queue = WorkQueue(original / 'work')
    queue.register('a', 'test', 'a', [original / 'input.json'])

    def work(spec):
        dump(original / 'out.json', {'ok': True})
        return {'outputs': [original / 'out.json']}

    queue.run('a', work)
    moved = tmp_path / 'moved'
    shutil.copytree(original, moved)
    assert WorkQueue(moved / 'work').audit() == []  # references are relative to the run folder
    dump(moved / 'out.json', {'ok': False})
    assert WorkQueue(moved / 'work').audit() == ['a']  # a changed output
    dump(original / 'input.json', {'a': 2})
    kept = WorkQueue(original / 'work')
    assert kept.audit(preserve=True) == ['a']  # a changed input
    assert kept.status('a') == 'completed' and WorkQueue(original / 'work').status('a') == 'completed'


# A run stopped with Ctrl-C (or killed, or refused by a bad key) resumes in the same --out folder.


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
    return [dict(job, id=j) for j, job in queue.jobs.items() if job['stage'] == stage]


def last_attempt(tmp_path, job_id):
    return WorkQueue(work(tmp_path)).last_attempt(job_id)


def test_ctrl_c_is_recorded_and_the_page_is_read_on_the_next_run(tmp_path):
    calls = []
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, StopOnce(calls, 'extraction', KeyboardInterrupt()))
    stopped = [j for j in jobs(tmp_path, 'region_extraction') if j['status'] == 'failed']
    assert len(stopped) == 1, 'the interrupted job must not stay running'
    assert last_attempt(tmp_path, stopped[0]['id'])['error']['type'] == 'KeyboardInterrupt'

    run(tmp_path, FakeBackend(calls))
    assert all(j['status'] == 'completed' for j in jobs(tmp_path, 'region_extraction'))


def test_a_job_left_running_by_a_killed_process_is_retried(tmp_path):
    calls = []
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, StopOnce(calls, 'extraction', KeyboardInterrupt()))
    job = next(j for j in jobs(tmp_path, 'region_extraction') if j['status'] == 'failed')
    # Rewind it to what a hard kill leaves behind: still 'running', its attempt unfinished.
    queue = WorkQueue(work(tmp_path))
    queue.jobs[job['id']]['status'] = 'running'
    queue.last_attempt(job['id']).update(status='running', error=None, finished_at=None)
    queue._save()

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


# --workers > 1: the worker threads share one job store; one commits while another is still running.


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
