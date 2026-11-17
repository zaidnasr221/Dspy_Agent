"""dspy_steps survives failed backend calls, stops on budget/credential errors and resumes saved steps."""
import sys
from copy import deepcopy

import pytest

from facade_dspy.backends.budget import BudgetStopped
from facade_dspy.core.storage import read
from facade_dspy.core.tool_protocol import AuthenticationFailure, InsufficientCredits, ToolFailure
from facade_dspy.extraction import dspy_steps
from helpers.dspy_steps import GOOD, SPANS, Backend, output

TEXT = {7: 'toggles: 150 mm max. 300 mm offset 10 mm'}
BOXES = {'d7': [0, 0, 1, 1]}


class Failing(Backend):
    """Raises the listed errors on the numbered calls (1-based), answers normally otherwise."""

    def __init__(self, answers, failures):
        super().__init__(answers)
        self.failures = failures

    def execute(self, task, prompt, schema, folder, heartbeat):
        number = len(self.calls) + 1
        if number in self.failures:
            self.calls.append(schema['title'])
            raise self.failures[number]
        return super().execute(task, prompt, schema, folder, heartbeat)


def run(backend, workdir):
    return dspy_steps.complete([output()], backend, workdir, {}, TEXT, page_spans=SPANS, detail_boxes=BOXES)


def test_failed_first_attempt_is_retried_in_its_own_folder(tmp_path):
    backend = Failing(deepcopy(GOOD), {1: ToolFailure('timeout')})
    done, log = run(backend, tmp_path / 'steps')
    assert done[0]['view_type'] == 'assembly_orthographic'
    assert all(item['accepted'] for item in log)
    drawing = next(item for item in log if item['step'] == 'ClassifyDrawing')
    assert 'error' in drawing['receipts'][0] and 'raw_response' in drawing['receipts'][1]
    folder = next((tmp_path / 'steps').glob('*_drawing'))
    assert sorted(p.name for p in folder.glob('attempt-*')) == ['attempt-00', 'attempt-01']


def test_both_attempts_failing_leaves_the_gap_without_crashing(tmp_path):
    backend = Failing(deepcopy(GOOD), {1: ToolFailure('timeout'), 2: ValueError('bad json')})
    done, log = run(backend, tmp_path / 'steps')
    assert done[0]['view_type'] is None
    assert next(item for item in log if item['step'] == 'ClassifyDrawing')['accepted'] is False
    assert not list((tmp_path / 'steps').glob('*_drawing/step.json'))   # not finished: retried on the next run


@pytest.mark.parametrize('error', [BudgetStopped('cap reached'), AuthenticationFailure('bad key'),
                                   InsufficientCredits('no credit')])
def test_budget_and_credential_errors_stop_the_run(tmp_path, error):
    backend = Failing(deepcopy(GOOD), {1: error})
    with pytest.raises(type(error)):
        run(backend, tmp_path / 'steps')
    assert len(backend.calls) == 1        # no second attempt, no later step


def test_finished_steps_are_saved_and_not_paid_again(tmp_path):
    first = Failing(deepcopy(GOOD), {3: BudgetStopped('cap reached')})
    with pytest.raises(BudgetStopped):
        run(first, tmp_path / 'steps')
    assert first.calls == ['DrawingDecision', 'PieceSpacing', 'FWRDecision']
    assert len(list((tmp_path / 'steps').glob('*/step.json'))) == 2
    second = Backend(deepcopy(GOOD))
    done, log = run(second, tmp_path / 'steps')
    assert second.calls == ['FWRDecision', 'PieceSpacing', 'RelationDecision']
    assert all(item['accepted'] for item in log) and sum(item.get('resumed', False) for item in log) == 2
    assert done[0]['view_type'] == 'assembly_orthographic'
    assert done[0]['assembly_database'][0]['relation'] == 'insertion'


def test_saved_step_is_redone_when_its_inputs_change(tmp_path):
    run(Backend(deepcopy(GOOD)), tmp_path / 'steps')
    again = Backend(deepcopy(GOOD))
    dspy_steps.complete([output()], again, tmp_path / 'steps', {}, {7: 'other text'}, page_spans=SPANS, detail_boxes=BOXES)
    assert again.calls.count('PieceSpacing') >= 1 and 'DrawingDecision' not in again.calls


def test_command_reruns_in_the_same_out_folder(tmp_path, monkeypatch):
    from facade_dspy.backends import openai_api
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from helpers.pipeline import pdf_file
    from helpers.relationships import PipelineBackend
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1,
                                   backend_factory=lambda *_: PipelineBackend([]))(pdf_url=pdf.as_uri())
    backends = []
    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda *a, **k: backends.append(Backend(deepcopy(GOOD))) or backends[-1])
    argv = ['dspy_steps', result.snapshot_directory, '--out', str(tmp_path / 'steps'), '--budget-usd', '0.5']
    monkeypatch.setattr(sys, 'argv', argv)
    dspy_steps.main()
    dspy_steps.main()
    assert backends[-1].calls == []
    assert read(tmp_path / 'steps' / 'dspy_steps_log.json') == [] or all(
        item.get('resumed') for item in read(tmp_path / 'steps' / 'dspy_steps_log.json'))
