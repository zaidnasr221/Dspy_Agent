"""Provider selection and the pipeline around a backend failure; synthetic fixtures, no API traffic."""

from pathlib import Path
import os
import socket
import subprocess
import sys
import pytest
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.backends.budget import Budget
from facade_dspy.core.storage import read
from helpers.pipeline import pdf_file
from helpers.pipeline import FakeBackend


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError('Network forbidden in provider tests')

    monkeypatch.setattr(socket.socket, 'connect', denied)
    monkeypatch.setenv('OPENAI_API_KEY', 'offline-openai-fixture-not-a-real-key')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'offline-anthropic-fixture-not-a-real-key')
    for name in ('FACADE_BACKEND', 'FACADE_MODEL'):
        monkeypatch.setenv(name, '')
        monkeypatch.delenv(name)


def test_central_selection_and_environment_precedence(monkeypatch):
    from facade_dspy.backends.model import resolve_model

    assert resolve_model().backend == 'openai'
    assert resolve_model().model == 'gpt-6.2-astra'
    assert resolve_model().api_key_env == 'OPENAI_API_KEY'
    monkeypatch.setenv('FACADE_BACKEND', 'anthropic')
    config = resolve_model()
    assert config.backend == 'anthropic' and config.api_key_env == 'ANTHROPIC_API_KEY'
    assert config.model == 'claude-sonnet-5-5'
    for removed in ('opencode', 'claude-code'):  # the CLI backends were removed (#216)
        with pytest.raises(ValueError):
            resolve_model(removed)
    with pytest.raises(ValueError):
        resolve_model('missing-backend')


@pytest.mark.parametrize(
    'task,stage',
    [
        ('identity', 'document_identity'),
        ('extraction', 'region_extraction'),
        ('review', 'selected_source_verification'),
    ],
)
def test_billing_stops_run_and_next_invocation_resumes(tmp_path, task, stage):
    from facade_dspy.core.tool_protocol import InsufficientCredits

    class OutOfCredits(FakeBackend):
        def execute(self, name, prompt, schema, folder, heartbeat=lambda: None):
            if name == task:
                raise InsufficientCredits('fixture: credits rejected')
            return super().execute(name, prompt, schema, folder, heartbeat)

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    first = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=1, backend_factory=lambda *_: OutOfCredits([]))
    with pytest.raises(InsufficientCredits):
        first(pdf_url=pdf.as_uri())
    run = first.run
    before = read(run / 'work' / 'attempts.json')
    failed = [a for a in before if a['status'] == 'failed']
    assert len(failed) == 1
    jobs = read(run / 'work' / 'queue.json')['jobs']
    assert next(j for j in jobs if j['id'] == failed[0]['job_id'])['stage'] == stage
    assert not any(j['status'] == 'running' for j in jobs)
    assert Budget(run, 1, 0.5).summary()['outstanding_reservations_usd'] == 0

    resumed = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=1, backend_factory=lambda *_: FakeBackend([]))
    result = resumed(pdf_url=pdf.as_uri())
    assert result.coverage['complete_proposal_pages'] == [1, 2]
    after = read(run / 'work' / 'attempts.json')
    for attempt in before:
        assert attempt in after
        if attempt['status'] == 'completed':
            assert sum(a['job_id'] == attempt['job_id'] for a in after) == 1
    assert [a['status'] for a in after if a['job_id'] == failed[0]['job_id']] == ['failed', 'completed']


def test_project_dotenv_is_loaded_without_overriding_the_environment_or_starting_a_backend(tmp_path, monkeypatch):
    """One path: the agent loads the project's .env at start (merged from two tests of that same load)."""
    import facade_dspy.pipeline.agent as program

    project = tmp_path / 'project'
    (project / 'facade_dspy').mkdir(parents=True)
    (project / '.env').write_text('OPENAI_API_KEY=offline-openai-fixture-not-a-real-key\n', encoding='utf-8')
    monkeypatch.setattr(program, 'PROJECT_ROOT', project)
    assert program.PROJECT_ROOT.resolve().is_relative_to(tmp_path.resolve())
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('PYTHON_DOTENV_DISABLED', raising=False)
    agent = program.FacadeExtractionAgent(index_only=True)
    assert agent.model_config.backend == 'openai'
    assert agent.model == 'gpt-6.2-astra' and agent.backend is None  # no live backend is built
    assert os.environ.get('OPENAI_API_KEY') == 'offline-openai-fixture-not-a-real-key'
    monkeypatch.setenv('OPENAI_API_KEY', 'existing-offline-fixture')
    program.FacadeExtractionAgent(index_only=True)
    assert os.environ['OPENAI_API_KEY'] == 'existing-offline-fixture'  # the environment wins over .env


def test_every_entry_point_answers_help():
    """The pipeline and the single-page runner expose --backend/--model; the evaluation tools start."""
    project = Path(__file__).parents[1]
    commands = [
        (['-m', 'facade_dspy', '--help'], '--backend'),
        ([str(project / 'evaluation' / 'test_pdf_page.py'), '--help'], '--backend'),
        (['-m', 'facade_dspy.evaluation.benchmark', '--help'], 'usage:'),
        (['-m', 'facade_dspy.evaluation.compare_batch', '--help'], 'usage:'),
    ]
    for argv, expected in commands:
        result = subprocess.run(
            [sys.executable, '-B', *argv], capture_output=True, text=True, encoding='utf-8', cwd=project, timeout=60
        )
        assert result.returncode == 0, (argv, result.stderr[-500:])
        output = result.stdout.lower()
        assert expected in output, argv
        assert expected == 'usage:' or '--model' in output, argv
