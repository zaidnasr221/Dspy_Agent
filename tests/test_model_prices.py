"""Issue #175: direct OpenAI backend prices come from a per-model table; side tools follow the run's model."""

import json
import re
from pathlib import Path
import pytest
from facade_dspy.backends import model as model_module
from facade_dspy.backends.budget import Budget
from facade_dspy.backends.model import openai_prices, resolve_model, side_tool_config
from facade_dspy.backends.openai_api import OpenAIResponses
from facade_dspy.knowledge import rules
from facade_dspy.backends.budget import BudgetStopped
import sys
from facade_dspy.backends import openai_api
from facade_dspy.extraction import fixing_trace
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file


PACKAGE = Path(model_module.__file__).resolve().parents[1]


def with_models(monkeypatch, models):
    original = rules.knowledge
    monkeypatch.setattr(
        rules, 'knowledge', lambda name: {'models': models} if name == 'model_prices' else original(name)
    )


def backend(tmp_path, monkeypatch, model, usage):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    api = OpenAIResponses(tmp_path, Budget(tmp_path, 50, 0.5), model)

    def request(endpoint, payload):
        if endpoint == '/input_tokens':
            return {'input_tokens': 1_000_000}
        return {
            'status': 'completed',
            'usage': usage,
            'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{"ok": true}'}]}],
        }

    monkeypatch.setattr(api, 'request', request)
    (tmp_path / 'inputs').mkdir(exist_ok=True)
    (tmp_path / 'inputs' / 'scope.json').write_text('{}', encoding='utf-8')
    return api


def test_table_lists_the_current_model_with_its_prices():
    price = openai_prices('gpt-6.1-sol')
    assert (price['input_per_million'], price['cached_input_per_million'], price['output_per_million']) == (
        2.0,
        0.10,
        10.0,
    )
    assert openai_prices('openai/gpt-6.1-sol') == price


def test_reserve_and_cost_follow_the_table(tmp_path, monkeypatch):
    with_models(
        monkeypatch,
        {
            'vision-test': dict(
                vision=True,
                input_per_million=3.0,
                cache_write_per_million=4.0,
                cached_input_per_million=0.5,
                output_per_million=20.0,
                max_standard_input_tokens=2_000_000,
            )
        },
    )
    usage = {
        'input_tokens': 1_000_000,
        'output_tokens': 100_000,
        'input_tokens_details': {'cached_tokens': 400_000, 'cache_write_tokens': 200_000},
    }
    api = backend(tmp_path, monkeypatch, 'vision-test', usage)
    result = api.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    row = json.loads((tmp_path / 'cost_ledger.json').read_text(encoding='utf-8'))[0]
    assert row['reserved_usd'] == pytest.approx(4.0 + 24000 * 20.0 / 1_000_000)  # input as written + max output (medium effort)
    assert result['reported_cost_usd'] == pytest.approx(
        400_000 * 3.0 / 1e6 + 200_000 * 4.0 / 1e6 + 400_000 * 0.5 / 1e6 + 100_000 * 20.0 / 1e6
    )


def test_input_limit_comes_from_the_table(tmp_path, monkeypatch):
    with_models(
        monkeypatch,
        {
            'small': dict(
                vision=True,
                input_per_million=1.0,
                cached_input_per_million=0.1,
                output_per_million=1.0,
                max_standard_input_tokens=1000,
            )
        },
    )
    api = backend(tmp_path, monkeypatch, 'small', {})
    with pytest.raises(Exception, match='threshold'):
        api.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)


def test_unlisted_or_non_vision_models_are_refused(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    with pytest.raises(ValueError, match='model_prices.json'):
        OpenAIResponses(tmp_path, Budget(tmp_path, 1, 0.5), 'unknown-model')
    with pytest.raises(ValueError, match='model_prices.json'):
        resolve_model('openai', 'unknown-model')
    with_models(
        monkeypatch,
        {
            'text-only': dict(
                vision=False,
                input_per_million=1.0,
                cached_input_per_million=0.1,
                output_per_million=1.0,
                max_standard_input_tokens=1000,
            )
        },
    )
    with pytest.raises(ValueError, match='model_prices.json'):
        openai_prices('text-only')


def test_side_tools_follow_the_main_run_backend_and_model(tmp_path, monkeypatch):
    with_models(
        monkeypatch,
        {
            'gpt-6.1-sol': openai_prices('gpt-6.1-sol'),
            'gpt-6.2-astra': openai_prices('gpt-6.2-astra'),
            'claude-sonnet-5-5': model_module.model_prices('anthropic', 'claude-sonnet-5-5'),
            'vision-test': dict(
                vision=True,
                input_per_million=3.0,
                cached_input_per_million=0.5,
                output_per_million=20.0,
                max_standard_input_tokens=272000,
            ),
        },
    )
    run = tmp_path / 'run' / 'abc'
    (run / 'snapshots' / 's1').mkdir(parents=True)
    selection = run / 'model_selection.json'
    selection.write_text(json.dumps({'backend': 'openai', 'model': 'vision-test'}), encoding='utf-8')
    assert (side_tool_config(run).backend, side_tool_config(run).model) == ('openai', 'vision-test')
    assert side_tool_config(run / 'snapshots' / 's1').model == 'vision-test'  # a published snapshot of that run
    assert side_tool_config(run, model='gpt-6.1-sol').model == 'gpt-6.1-sol'  # --model wins
    selection.write_text(json.dumps({'backend': 'anthropic', 'model': 'claude-sonnet-5-5'}), encoding='utf-8')
    config = side_tool_config(run)
    assert (config.backend, config.model, config.api_key_env) == ('anthropic', 'claude-sonnet-5-5', 'ANTHROPIC_API_KEY')
    # A run read by a removed CLI backend (#216): its side tools use the defaults.
    selection.write_text(json.dumps({'backend': 'claude-code', 'model': 'claude-sonnet-5-5'}), encoding='utf-8')
    assert (side_tool_config(run).backend, side_tool_config(run).model) == ('openai', 'gpt-6.2-astra')
    assert side_tool_config(run, backend='openai').model == 'gpt-6.2-astra'  # --backend wins, its own default model
    assert (side_tool_config(None).backend, side_tool_config(None).model) == ('openai', 'gpt-6.2-astra')
    with pytest.raises(ValueError, match='model_prices.json'):
        side_tool_config(None, backend='openai', model='unknown-model')


def test_side_tools_build_the_backend_like_the_pipeline(tmp_path, monkeypatch):
    import argparse
    from facade_dspy.backends.model import side_tool_backend
    from facade_dspy.backends.model import add_model_arguments
    from facade_dspy.backends.anthropic_api import AnthropicMessages

    parser = argparse.ArgumentParser()
    add_model_arguments(parser, side_tool=True)
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    built = side_tool_backend(
        parser.parse_args([]), None, tmp_path, Budget(tmp_path, 1, 0.5), reasoning_effort='medium'
    )
    assert isinstance(built, OpenAIResponses) and built.reasoning_effort == 'medium'
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'model_selection.json').write_text(
        json.dumps({'backend': 'anthropic', 'model': 'claude-sonnet-5-5'}), encoding='utf-8'
    )
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    built = side_tool_backend(parser.parse_args([]), run, tmp_path, Budget(tmp_path, 1, 0.5))
    assert isinstance(built, AnthropicMessages) and built.model == 'claude-sonnet-5-5'


def test_no_model_name_is_hard_coded_outside_the_model_settings():
    offenders = [
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob('*.py')
        if path.name != 'model.py' and re.search(r"['\"](?:openai/)?gpt-[\w.-]+['\"]", path.read_text(encoding='utf-8'))
    ]
    assert offenders == []


# A call that cost more than its reservation is not ignored: the budget keeps room for another overrun of
# that size per call in flight, or stops before starting the next call (#188).


def test_no_overrun_keeps_the_old_behaviour(tmp_path):
    budget = Budget(tmp_path, 1, 0.25)
    budget.settle(budget.reserve('a', {}), {'total_cost_usd': 0.25})
    budget.reserve('b', {})
    budget.reserve('c', {})
    budget.reserve('d', {})  # 0.25 spent + 0.5 held + 0.25 = 1.0, exactly the cap
    with pytest.raises(BudgetStopped, match='Next reservation cannot fit'):
        budget.reserve('e', {})
    assert budget.summary()['largest_overrun_usd'] == 0


def test_an_overrun_stops_calls_the_money_left_cannot_cover(tmp_path):
    budget = Budget(tmp_path / 'over', 1, 0.1)
    budget.settle(budget.reserve('a', {}), {'total_cost_usd': 0.4})  # 0.3 USD over its reservation
    assert budget.summary()['largest_overrun_usd'] == pytest.approx(0.3)
    budget.reserve('b', {})  # 0.4 spent + 0.1 + room for one overrun (0.3) = 0.8 <= 1
    with pytest.raises(BudgetStopped, match=r'cost 0\.3000 USD more than its reservation'):
        budget.reserve('c', {})  # 0.4 + 0.1 held + 0.1 + 2 x 0.3 = 1.2 > 1
    # Without the overrun the same calls start.
    plain = Budget(tmp_path / 'plain', 1, 0.1)
    plain.settle(plain.reserve('a', {}), {'total_cost_usd': 0.1})
    plain.reserve('b', {})
    plain.reserve('c', {})


# #204: the fixing-trace command releases what a timed-out call held, even when the run stops on it.


def test_a_timed_out_call_does_not_keep_its_reservation(tmp_path, monkeypatch):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: FakeBackend([]))(
        pdf_url=pdf.as_uri()
    )

    class Sender:
        def __init__(self, budget):
            self.budget = budget

    def times_out(extraction, source, folder, backend, heartbeat):
        attempt = backend.budget.reserve('trace', dict(backend='fake'), amount=0.1)
        backend.budget.mark_sent_without_reply(attempt, 'fake timeout')  # what a real backend does
        raise TimeoutError('The read operation timed out')

    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda run, budget, model, **_: Sender(budget))
    monkeypatch.setattr(fixing_trace, 'trace_empty_paths', times_out)
    out = tmp_path / 'traces'
    argv = ['fixing_trace', result.snapshot_directory, '--pages', '1', '--out', str(out), '--budget-usd', '0.5']
    monkeypatch.setattr(sys, 'argv', argv)
    with pytest.raises(TimeoutError):
        fixing_trace.main()
    summary = Budget(out, 0.5, 0.05).summary()
    assert summary['outstanding_reservations_usd'] == 0
    assert summary['unverified_calls'] == 1 and summary['unverified_reserved_usd'] == pytest.approx(0.1)
