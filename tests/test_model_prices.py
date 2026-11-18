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
                cached_input_per_million=0.5,
                output_per_million=20.0,
                max_standard_input_tokens=2_000_000,
            )
        },
    )
    usage = {'input_tokens': 1_000_000, 'output_tokens': 100_000, 'input_tokens_details': {'cached_tokens': 400_000}}
    api = backend(tmp_path, monkeypatch, 'vision-test', usage)
    result = api.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    row = json.loads((tmp_path / 'cost_ledger.json').read_text(encoding='utf-8'))[0]
    assert row['reserved_usd'] == pytest.approx(3.0 + 16000 * 20.0 / 1_000_000)  # input + max output
    assert result['reported_cost_usd'] == pytest.approx(
        600_000 * 3.0 / 1e6 + 400_000 * 0.5 / 1e6 + 100_000 * 20.0 / 1e6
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
    selection.write_text(json.dumps({'backend': 'claude-code', 'model': 'claude-sonnet-5-5'}), encoding='utf-8')
    config = side_tool_config(run)
    assert (config.backend, config.model, config.api_key_env) == (
        'claude-code',
        'claude-sonnet-5-5',
        'ANTHROPIC_API_KEY',
    )
    assert side_tool_config(run, backend='openai').model == 'gpt-6.1-sol'  # --backend wins, its own default model
    assert (side_tool_config(None).backend, side_tool_config(None).model) == ('openai', 'gpt-6.1-sol')
    with pytest.raises(ValueError, match='model_prices.json'):
        side_tool_config(None, backend='openai', model='unknown-model')


def test_side_tools_build_the_backend_like_the_pipeline(tmp_path, monkeypatch):
    import argparse
    from facade_dspy.backends.backend_factory import side_tool_backend
    from facade_dspy.backends.model import add_side_backend_arguments
    from facade_dspy.backends import claude_tool

    class ClaudeCode:  # records how it was built; no CLI is started
        def __init__(self, run, budget, command, model, cli_budget, accept_estimates):
            self.command, self.model, self.accept = command, model, accept_estimates

    monkeypatch.setattr(claude_tool, 'ClaudeCode', ClaudeCode)
    parser = argparse.ArgumentParser()
    add_side_backend_arguments(parser)
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    built = side_tool_backend(
        parser.parse_args([]), None, tmp_path, Budget(tmp_path, 1, 0.5), reasoning_effort='medium'
    )
    assert isinstance(built, OpenAIResponses) and built.reasoning_effort == 'medium'
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'model_selection.json').write_text(
        json.dumps({'backend': 'claude-code', 'model': 'claude-sonnet-5-5'}), encoding='utf-8'
    )
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    args = parser.parse_args(['--accept-cli-cost-estimates', '--backend-executable', 'claude'])
    built = side_tool_backend(args, run, tmp_path, Budget(tmp_path, 1, 0.5))
    assert isinstance(built, ClaudeCode)
    assert (built.command, built.model, built.accept) == (['claude'], 'claude-sonnet-5-5', True)


def test_no_model_name_is_hard_coded_outside_the_model_settings():
    offenders = [
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob('*.py')
        if path.name != 'model.py' and re.search(r"['\"](?:openai/)?gpt-[\w.-]+['\"]", path.read_text(encoding='utf-8'))
    ]
    assert offenders == []
