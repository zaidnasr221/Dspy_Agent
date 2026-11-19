"""Checkpoints depend on what decides a reading (its stage contract), not on the bytes of source files:
a comment or a change in an unused backend never blocks a resume; a changed prompt, schema, model,
knowledge file or stage version refuses it with the reason; a run written before contracts is refused."""

import json
import shutil
from pathlib import Path

import pytest

from facade_dspy.core import code_refs, reading_contract
from facade_dspy.core.storage import read
from facade_dspy.pipeline import agent
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file

STAGES = ('document_identity', 'region_extraction', 'selected_source_verification', 'relationship_verification')


def first_run(tmp_path):
    calls, pdf = [], pdf_file(tmp_path / 'fixture.pdf', pages=2)

    def run():
        return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
            pdf_url=pdf.as_uri()
        )

    return Path(run().output_directory), run, calls


def specs(run_path):
    from facade_dspy.core.queue import WorkQueue

    queue = WorkQueue(run_path / 'work')
    try:
        return [json.loads(row['spec']) for row in queue.db.execute('SELECT spec FROM jobs')]
    finally:
        queue.db.close()


def edited_package(tmp_path, monkeypatch, edits):
    """A copy of the package with the given files changed, used for every source-file hash from now on."""
    copy = tmp_path / 'package'
    shutil.copytree(code_refs.PACKAGE_ROOT, copy, ignore=shutil.ignore_patterns('__pycache__'))
    for relative, change in edits.items():
        path = copy / relative
        path.write_bytes(change(path.read_bytes()))
    monkeypatch.setattr(code_refs, 'PACKAGE_ROOT', copy)
    return copy


COMMENTS = {
    'pipeline/agent.py': lambda b: b + b'\n# a comment\n',
    'knowledge/rules.py': lambda b: b + b'\n# a comment\n',
    'backends/claude_tool.py': lambda b: b + b'\n# an unused backend changed\n',
    'backends/opencode_tool.py': lambda b: b + b'\n# an unused backend changed\n',
    'core/queue.py': lambda b: b + b'\n# a comment\n',
}


def test_every_stage_has_a_contract_and_no_job_hashes_source_files(tmp_path):
    run_path, _, _ = first_run(tmp_path)
    for stage in STAGES:
        saved = read(run_path / 'contracts' / f'{stage}.json')
        assert saved['stage'] == stage and saved['backend'] == 'openai' and saved['knowledge']
    for spec in specs(run_path):
        assert not any(ref.startswith('code:') for ref in spec['inputs']) and 'worker_code_sha256' not in spec
        if spec['stage'] in STAGES:
            assert f"run:contracts/{spec['stage']}.json" in spec['inputs']


def test_comments_and_unused_backend_changes_do_not_block_resume(tmp_path, monkeypatch):
    run_path, run, calls = first_run(tmp_path)
    edited_package(tmp_path, monkeypatch, COMMENTS)
    before = list(calls)
    assert run().coverage['complete_proposal_pages'] == [1, 2]
    assert calls == before


@pytest.mark.parametrize(
    'change,reason',
    [
        (
            lambda mp: mp.setattr(agent, 'READING_RULES', agent.READING_RULES + '\nRead every label twice.'),
            'prompt_sha256',
        ),
        (
            lambda mp: mp.setitem(
                reading_contract.STAGE_VERSIONS,
                'region_extraction',
                reading_contract.STAGE_VERSIONS['region_extraction'] + 1,
            ),
            'stage_version',
        ),
        (
            lambda mp: mp.setitem(
                reading_contract.BACKEND_REQUEST_VERSIONS,
                'openai',
                reading_contract.BACKEND_REQUEST_VERSIONS['openai'] + 1,
            ),
            'backend_request_version',
        ),
    ],
    ids=['prompt', 'stage-version', 'backend-request'],
)
def test_what_decides_a_reading_refuses_the_resume_with_the_reason(tmp_path, monkeypatch, change, reason):
    run_path, run, calls = first_run(tmp_path)
    change(monkeypatch)
    before = list(calls)
    with pytest.raises(ValueError, match=f'Reading contract changed for .*{reason}'):
        run()
    assert calls == before


def test_a_changed_schema_refuses_the_resume(tmp_path, monkeypatch):
    run_path, run, calls = first_run(tmp_path)
    schema = agent.VisualReview.model_json_schema()
    schema['description'] = 'changed'
    monkeypatch.setattr(agent.VisualReview, 'model_json_schema', classmethod(lambda cls, *a, **k: schema))
    with pytest.raises(ValueError, match='selected_source_verification .*schema_sha256'):
        run()


def test_a_changed_knowledge_file_refuses_the_resume_and_names_it(tmp_path, monkeypatch):
    run_path, run, calls = first_run(tmp_path)
    knowledge = tmp_path / 'knowledge'
    shutil.copytree(reading_contract.KNOWLEDGE_DIR, knowledge)
    path = knowledge / 'classes.json'
    path.write_text(path.read_text(encoding='utf-8').replace('}', ' }', 1), encoding='utf-8')
    monkeypatch.setattr(reading_contract, 'KNOWLEDGE_DIR', knowledge)
    with pytest.raises(ValueError, match='knowledge/classes.json'):
        run()


def test_line_endings_of_a_knowledge_file_do_not_matter(tmp_path, monkeypatch):
    run_path, run, calls = first_run(tmp_path)
    knowledge = tmp_path / 'knowledge'
    shutil.copytree(reading_contract.KNOWLEDGE_DIR, knowledge)
    for path in knowledge.glob('*.json'):
        raw = path.read_bytes().replace(b'\r\n', b'\n')
        path.write_bytes(raw.replace(b'\n', b'\r\n') if b'\r\n' not in path.read_bytes() else raw)
    monkeypatch.setattr(reading_contract, 'KNOWLEDGE_DIR', knowledge)
    before = list(calls)
    run()
    assert calls == before


def test_the_fixing_trace_prompt_and_schema_are_in_the_region_contract(tmp_path, monkeypatch):
    """With --trace-fixing-paths the region job also sends fixing_trace.PROMPT and the Trace schema."""
    from facade_dspy.extraction import fixing_trace

    calls, pdf = [], pdf_file(tmp_path / 'fixture.pdf', pages=2)

    def run(trace, out):
        return FacadeExtractionAgent(
            out=tmp_path / out, budget_usd=1, trace_fixing_paths=trace, backend_factory=lambda *_: FakeBackend(calls)
        )(pdf_url=pdf.as_uri())

    traced = Path(run(True, 'traced').output_directory)
    plain = Path(run(False, 'plain').output_directory)
    assert set(read(traced / 'contracts' / 'region_extraction.json')['settings']) == {
        'fixing_trace_prompt_sha256',
        'fixing_trace_schema_sha256',
    }
    assert 'settings' not in read(plain / 'contracts' / 'region_extraction.json')
    monkeypatch.setattr(fixing_trace, 'PROMPT', fixing_trace.PROMPT + ' Trace twice.')
    before = list(calls)
    run(False, 'plain')  # without the flag the trace prompt is not used
    with pytest.raises(ValueError, match='region_extraction .*settings'):
        run(True, 'traced')
    assert calls == before


def test_a_run_written_before_reading_contracts_is_refused_before_any_model_call(tmp_path):
    """Checkpoints that hashed source files (before contracts) cannot be verified: start a new --out."""
    from facade_dspy.core.queue import WorkQueue

    run_path, run, calls = first_run(tmp_path)
    queue = WorkQueue(run_path / 'work')
    try:
        job = queue.db.execute("SELECT id,spec FROM jobs WHERE stage='region_extraction' LIMIT 1").fetchone()
        spec = json.loads(job['spec'])
        spec['inputs']['code:program.py'] = 'a' * 64
        with queue.transaction():
            queue.db.execute('UPDATE jobs SET spec=? WHERE id=?', (json.dumps(spec, sort_keys=True), job['id']))
    finally:
        queue.db.close()
    before = list(calls)
    with pytest.raises(ValueError, match='written before reading contracts.*new --out'):
        run()
    assert calls == before  # refused before any model call, the run is kept
