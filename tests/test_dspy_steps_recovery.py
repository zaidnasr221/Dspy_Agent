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
    assert not list((tmp_path / 'steps').glob('*_drawing/step.json'))  # not finished: retried on the next run


@pytest.mark.parametrize(
    'error', [BudgetStopped('cap reached'), AuthenticationFailure('bad key'), InsufficientCredits('no credit')]
)
def test_budget_and_credential_errors_stop_the_run(tmp_path, error):
    backend = Failing(deepcopy(GOOD), {1: error})
    with pytest.raises(type(error)):
        run(backend, tmp_path / 'steps')
    assert len(backend.calls) == 1  # no second attempt, no later step


def test_finished_steps_are_saved_and_not_paid_again(tmp_path):
    first = Failing(deepcopy(GOOD), {3: BudgetStopped('cap reached')})
    with pytest.raises(BudgetStopped):
        run(first, tmp_path / 'steps')
    assert first.calls == ['DrawingDecision', 'PieceSpacing', 'PieceSpacing']
    assert len(list((tmp_path / 'steps').glob('*/step.json'))) == 2
    second = Failing(deepcopy(GOOD), {})  # same backend, no failure this time
    done, log = run(second, tmp_path / 'steps')
    assert second.calls == ['PieceSpacing', 'PieceSpacing', 'RelationDecision']
    assert all(item['accepted'] for item in log) and sum(item.get('resumed', False) for item in log) == 2
    assert done[0]['view_type'] == 'assembly_orthographic'
    assert done[0]['assembly_database'][0]['relation'] == 'insertion'


def test_saved_step_is_redone_when_its_inputs_change(tmp_path):
    run(Backend(deepcopy(GOOD)), tmp_path / 'steps')
    again = Backend(deepcopy(GOOD))
    dspy_steps.complete(
        [output()], again, tmp_path / 'steps', {}, {7: 'revised: 150 max. 300'}, page_spans=SPANS, detail_boxes=BOXES
    )
    assert again.calls.count('PieceSpacing') >= 1 and 'DrawingDecision' not in again.calls


def test_reused_steps_do_not_count_toward_max_calls(tmp_path):
    """More gaps than max_calls: each rerun reuses what was accepted for free and moves on to the rest."""

    def limited(backend):
        return dspy_steps.complete(
            [output()], backend, tmp_path / 'steps', {}, TEXT, max_calls=1, page_spans=SPANS, detail_boxes=BOXES
        )

    first = Backend(deepcopy(GOOD))
    limited(first)
    assert first.calls == ['DrawingDecision']
    second = Backend(deepcopy(GOOD))
    _, log = limited(second)
    assert second.calls == ['PieceSpacing']  # the drawing step is reused, not paid again
    assert [item['step'] for item in log if item.get('resumed')] == ['ClassifyDrawing']
    third = Backend(deepcopy(GOOD))
    limited(third)
    assert third.calls == ['PieceSpacing']  # the next article


def test_saved_step_is_redone_when_its_contract_changes(tmp_path):
    run(Backend(deepcopy(GOOD)), tmp_path / 'steps')
    same = Backend(deepcopy(GOOD))
    run(same, tmp_path / 'steps')
    assert same.calls == []
    other_model = Backend(deepcopy(GOOD))
    other_model.model = 'another-model'
    run(other_model, tmp_path / 'steps')
    assert sorted(other_model.calls) == [
        'DrawingDecision',
        'PieceSpacing',
        'PieceSpacing',
        'PieceSpacing',
        'RelationDecision',
    ]
    assert read(next((tmp_path / 'steps').glob('*_drawing')) / 'step.json')['contract']['model'] == 'another-model'


def test_command_reruns_in_the_same_out_folder(tmp_path, monkeypatch):
    """The command on a snapshot with gaps: the first run pays and saves, the rerun pays nothing and
    reports every step as resumed."""
    from facade_dspy.backends import openai_api
    from facade_dspy.core.storage import dump, intermediate
    from facade_dspy.output.publication import published_directory
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from helpers.pipeline import pdf_file
    from helpers.relationships import PipelineBackend

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: PipelineBackend([]))(
        pdf_url=pdf.as_uri()
    )
    snapshot = published_directory(result.snapshot_directory)
    dump(intermediate(snapshot, 'detail_outputs'), [output()])  # a detail with gaps to fill
    complete = dspy_steps.complete
    monkeypatch.setattr(
        dspy_steps,
        'complete',
        lambda outputs, backend, workdir, images, page_text, max_calls, **_: complete(
            outputs, backend, workdir, images, TEXT, max_calls, page_spans=SPANS, detail_boxes=BOXES
        ),
    )
    backends = []
    monkeypatch.setattr(
        openai_api, 'OpenAIResponses', lambda *a, **k: backends.append(Backend(deepcopy(GOOD))) or backends[-1]
    )
    argv = ['dspy_steps', result.snapshot_directory, '--out', str(tmp_path / 'steps'), '--budget-usd', '0.5']
    monkeypatch.setattr(sys, 'argv', argv)
    dspy_steps.main()
    assert len(backends[-1].calls) == 5
    first = read(tmp_path / 'steps' / 'dspy_steps_log.json')
    assert len(first) == 5 and all(item['accepted'] and not item.get('resumed') for item in first)
    dspy_steps.main()
    assert backends[-1].calls == []
    again = read(tmp_path / 'steps' / 'dspy_steps_log.json')
    assert len(again) == 5 and all(item.get('resumed') for item in again)
    assert read(tmp_path / 'steps' / 'data/internal/detail_outputs.json')[0]['view_type'] == 'assembly_orthographic'


class Caching(Backend):
    """Like the OpenAI and Anthropic backends: the same request replays its saved reply for free, unless
    FRESH_READ is set. `paid` counts the requests really sent."""

    def __init__(self, answers):
        super().__init__(answers)
        self.saved, self.paid = {}, 0

    def execute(self, task, prompt, schema, folder, heartbeat):
        from facade_dspy.core.tool_protocol import FRESH_READ

        key = (schema['title'], prompt, (folder / 'inputs.json').read_text(encoding='utf-8'))
        if key in self.saved and not FRESH_READ.get():
            return dict(self.saved[key], cache_hit=True)
        self.paid += 1
        self.saved[key] = super().execute(task, prompt, schema, folder, heartbeat)
        return self.saved[key]


REJECTED = dict(view_type='table', reason='guess', evidence='not on the page')


def test_a_rejected_answer_is_asked_again_with_a_fresh_request_not_replayed(tmp_path):
    """BestOfN's second attempt sends the same request: replayed, it would be rejected again for free."""
    backend = Caching(dict(deepcopy(GOOD), DrawingDecision=[REJECTED, GOOD['DrawingDecision']]))
    done, log = run(backend, tmp_path / 'steps')
    assert next(item for item in log if item['step'] == 'ClassifyDrawing')['accepted'] is True
    assert done[0]['view_type'] == 'assembly_orthographic'
    assert backend.calls.count('DrawingDecision') == 2  # the second attempt was really sent


def test_a_rejected_step_is_not_saved_and_a_rerun_asks_only_it_with_a_fresh_request(tmp_path):
    answers = dict(deepcopy(GOOD), DrawingDecision=[REJECTED, REJECTED, GOOD['DrawingDecision']])
    backend = Caching(answers)
    done, log = run(backend, tmp_path / 'steps')
    assert done[0]['view_type'] is None  # rejected by both attempts
    assert next(item for item in log if item['step'] == 'ClassifyDrawing')['accepted'] is False
    assert not list((tmp_path / 'steps').glob('*_drawing/step.json'))  # not saved
    calls, paid = len(backend.calls), backend.paid
    done, _ = run(backend, tmp_path / 'steps')  # same backend, its saved replies included
    assert backend.calls[calls:] == ['DrawingDecision']  # only the rejected step is asked again
    assert backend.paid == paid + 1  # as a fresh request, not the saved rejected reply
    assert done[0]['view_type'] == 'assembly_orthographic'


def test_the_command_releases_what_timed_out_and_killed_calls_held(tmp_path, monkeypatch):
    """#204: --budget-usd is cumulative per --out, so a reservation kept for good would block that money in the
    folder. A call that timed out after sending, and one left by a killed run, are released at the end and
    reported as unverified."""
    from facade_dspy.backends import openai_api
    from facade_dspy.backends.budget import Budget
    from facade_dspy.core.storage import dump, intermediate
    from facade_dspy.output.publication import published_directory
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from helpers.pipeline import pdf_file
    from helpers.relationships import PipelineBackend

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: PipelineBackend([]))(
        pdf_url=pdf.as_uri()
    )
    dump(intermediate(published_directory(result.snapshot_directory), 'detail_outputs'), [output()])
    complete = dspy_steps.complete
    monkeypatch.setattr(
        dspy_steps,
        'complete',
        lambda outputs, backend, workdir, images, page_text, max_calls, **_: complete(
            outputs, backend, workdir, images, TEXT, max_calls, page_spans=SPANS, detail_boxes=BOXES
        ),
    )

    class TimesOutOnce(Backend):
        def __init__(self, budget):
            super().__init__(deepcopy(GOOD))
            self.budget, self.timed_out = budget, False

        def execute(self, task, prompt, schema, folder, heartbeat):
            if not self.timed_out:
                self.timed_out = True
                attempt = self.budget.reserve('first', dict(backend='fake'), amount=0.1)
                self.budget.mark_sent_without_reply(attempt, 'fake timeout')  # what a real backend does
                raise TimeoutError('The read operation timed out')
            return super().execute(task, prompt, schema, folder, heartbeat)

    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda run, budget, model, **_: TimesOutOnce(budget))
    out = tmp_path / 'steps'
    killed = Budget(out, 0.5, 0.1)
    killed.reserve('killed', dict(backend='fake'), amount=0.05)  # a run in this --out that was killed here
    monkeypatch.setattr(
        sys, 'argv', ['dspy_steps', result.snapshot_directory, '--out', str(out), '--budget-usd', '0.5']
    )
    dspy_steps.main()
    summary = Budget(out, 0.5, 0.1).summary()
    assert summary['outstanding_reservations_usd'] == 0  # nothing stays blocked in the folder
    assert summary['unverified_calls'] == 2 and summary['unverified_reserved_usd'] == pytest.approx(0.15)
