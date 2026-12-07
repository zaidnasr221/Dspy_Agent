"""#405: the dspy_steps side tool publishes through the main export, so with no step accepted its deliverables
are the main run's: placements, catalogue unit, answers.json, questions and references."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from facade_dspy.extraction import dspy_steps
from facade_dspy.pipeline.agent import FacadeExtractionAgent

ROOT = Path(__file__).resolve().parents[1]
DELIVERABLES = ('article_db', 'assembly_db', 'questions', 'references')

class Rejects:
    """Every step answered with nothing printed: no step is accepted, so nothing is filled."""

    def execute(self, task, prompt, schema, folder):
        return dict(output={}, raw_response=None)

def _side_tool(run, out, monkeypatch):
    from facade_dspy.backends import openai_api

    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda *a, **k: Rejects())
    monkeypatch.setattr(sys, 'argv', ['dspy_steps', str(run), '--out', str(out), '--budget-usd', '0.5'])
    dspy_steps.main()
    return {name: json.loads((out / 'data' / f'{name}.json').read_text('utf-8')) for name in DELIVERABLES}

def test_with_no_step_accepted_the_side_tool_gives_the_golden_deliverables(tmp_path, monkeypatch):
    golden = ROOT / 'tests' / 'golden' / 'mx_toggle'
    catalogues = json.loads((ROOT / 'tests' / 'golden' / 'catalogues.json').read_text('utf-8'))
    pdf = ROOT / catalogues['mx_toggle']['pdf']
    if not pdf.exists():
        pytest.skip(f'{pdf.relative_to(ROOT)} is not in the repository')
    shutil.copytree(golden / 'run', tmp_path / 'saved')
    [run] = (tmp_path / 'saved').iterdir()
    [snapshot] = (run / 'snapshots').iterdir()
    shutil.copy2(pdf, snapshot / 'source.pdf')  # a saved run keeps its PDF; the golden copy leaves it out
    answers = [dict(profile_id='LA026', field='color', value='Grey')]
    (snapshot / 'answers.json').write_text(json.dumps(answers), encoding='utf-8')
    produced = _side_tool(run, tmp_path / 'steps', monkeypatch)
    expected = {name: json.loads((golden / 'expected' / f'{name}.json').read_text('utf-8')) for name in DELIVERABLES}
    # the reviewer's answer is applied as in the main run; everything else is the golden output
    [la026] = [a for a in produced['article_db']['articles'] if a['profile_id'] == 'LA026']
    assert la026['color'] == 'grey'
    la026['color'] = next(a for a in expected['article_db']['articles'] if a['profile_id'] == 'LA026')['color']
    assert produced['article_db']['articles'] == expected['article_db']['articles']
    assert any(a['placements'] for a in produced['article_db']['articles'])
    for name in ('assembly_db', 'references'):
        assert produced[name] == expected[name]

def test_the_side_tool_output_is_a_replay_of_the_run(tmp_path, monkeypatch):
    from helpers.pipeline import pdf_file
    from helpers.relationships import PipelineBackend

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    live = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: PipelineBackend([]))(
        pdf_url=pdf.as_uri()
    )
    replay = FacadeExtractionAgent(out=tmp_path / 'replay', reuse=live.output_directory, replay=True)(
        pdf_url=pdf.as_uri()
    )
    produced = _side_tool(live.snapshot_directory, tmp_path / 'steps', monkeypatch)
    data = Path(replay.snapshot_directory) / 'data'
    for name in DELIVERABLES:
        assert produced[name] == json.loads((data / f'{name}.json').read_text('utf-8')), name
