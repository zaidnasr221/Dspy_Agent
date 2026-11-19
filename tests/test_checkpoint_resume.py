from pathlib import Path

import pytest

from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.core.storage import read
from helpers.pipeline import FakeBackend, pdf_file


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
