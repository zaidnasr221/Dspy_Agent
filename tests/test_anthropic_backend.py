"""Issue #176: Anthropic Messages API backend (no CLI): one call, counted input, exact reservation,
max_tokens cap, cost from usage, prices from the shared table. No network: requests are faked."""
import io
import json
from urllib.error import HTTPError

import pytest

from facade_dspy.backends import anthropic_api
from facade_dspy.backends.anthropic_api import AnthropicMessages, parse_json, usage_cost
from facade_dspy.backends.budget import Budget
from facade_dspy.backends.model import model_prices, resolve_model
from facade_dspy.core.storage import read
from facade_dspy.core.tool_protocol import (AuthenticationFailure, IncompleteRead, InsufficientCredits,
                                            RateLimitFailure, ToolFailure)


def reply(text='{"ok": true}', stop='end_turn', usage=None):
    return {'content': [{'type': 'text', 'text': text}], 'stop_reason': stop,
            'usage': usage or {'input_tokens': 1000, 'output_tokens': 200,
                               'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0}}


def backend(tmp_path, monkeypatch, sent, answer=None, model='claude-sonnet-5-5', count=1000):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    api = AnthropicMessages(tmp_path, Budget(tmp_path, 5, .5), model)

    def request(endpoint, payload):
        sent.append((endpoint, payload))
        return {'input_tokens': count} if endpoint == '/count_tokens' else (answer or reply())
    monkeypatch.setattr(api, 'request', request)
    folder = tmp_path / 'inputs'
    folder.mkdir(exist_ok=True)
    (folder / 'source.png').write_bytes(b'png-1')
    (folder / 'focus.png').write_bytes(b'png-2')
    (folder / 'scope.json').write_text('{"unit": 1}', encoding='utf-8')
    return api, folder


def test_one_call_with_images_counted_first_and_exact_reservation(tmp_path, monkeypatch):
    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent)
    result = api.execute('extraction', 'read the page', {'type': 'object'}, folder, lambda: None)
    assert [endpoint for endpoint, _ in sent] == ['/count_tokens', '']        # count, then one call
    message = sent[1][1]
    assert message['model'] == 'claude-sonnet-5-5' and message['max_tokens'] == 16000
    images = [b for b in message['messages'][0]['content'] if b['type'] == 'image']
    assert len(images) == 2 and images[0]['source']['media_type'] == 'image/png'
    row = read(tmp_path / 'cost_ledger.json')[0]
    assert row['reserved_usd'] == pytest.approx((1000 * 2.0 + 16000 * 10.0) / 1e6)
    assert result['output'] == {'ok': True} and result['backend'] == 'anthropic'
    assert result['reported_cost_usd'] == pytest.approx((1000 * 2.0 + 200 * 10.0) / 1e6)


def test_cost_counts_cache_writes_reads_and_the_long_prompt_tier():
    sonnet = model_prices('anthropic', 'claude-sonnet-5-5')
    usage = {'input_tokens': 1000, 'cache_creation_input_tokens': 2000, 'cache_read_input_tokens': 3000, 'output_tokens': 400}
    assert usage_cost(sonnet, usage) == pytest.approx((1000 * 2 + 2000 * 2.5 + 3000 * .10 + 400 * 10) / 1e6)
    haiku = model_prices('anthropic', 'claude-haiku-5-5')
    short = {'input_tokens': 50_000, 'output_tokens': 1000}
    long = {'input_tokens': 150_000, 'output_tokens': 1000}
    assert usage_cost(haiku, short) == pytest.approx((50_000 * .10 + 1000 * .50) / 1e6)
    assert usage_cost(haiku, long) == pytest.approx((150_000 * .50 + 1000 * 2.50) / 1e6)


def test_long_prompt_tier_is_reserved_too(tmp_path, monkeypatch):
    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent, model='claude-haiku-5-5', count=120_000)
    api.execute('review', 'check', {}, folder, lambda: None)
    assert read(tmp_path / 'cost_ledger.json')[0]['reserved_usd'] == pytest.approx((120_000 * .50 + 5000 * 2.50) / 1e6)


def test_same_request_replays_the_saved_reply_at_no_cost(tmp_path, monkeypatch):
    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent)
    first = api.execute('extraction', 'read', {}, folder, lambda: None)
    again = api.execute('extraction', 'read', {}, folder, lambda: None)
    assert len(sent) == 2 and again['cache_hit'] and again['reported_cost_usd'] == 0
    assert again['output'] == first['output']


def test_max_tokens_stop_is_an_incomplete_read_and_bad_json_fails(tmp_path, monkeypatch):
    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent, answer=reply(stop='max_tokens'))
    with pytest.raises(IncompleteRead):
        api.execute('extraction', 'read', {}, folder, lambda: None)
    (tmp_path / 'b').mkdir()
    api, folder = backend(tmp_path / 'b', monkeypatch, sent, answer=reply(text='no json here'))
    with pytest.raises(ToolFailure, match='JSON'):
        api.execute('extraction', 'read', {}, folder, lambda: None)


def test_json_in_a_code_fence_is_read():
    assert parse_json('```json\n{"a": 1}\n```') == {'a': 1}
    assert parse_json('Here it is: {"a": [1, 2]}') == {'a': [1, 2]}
    assert parse_json('[1, 2]') is None


@pytest.mark.parametrize('code,body,error', [
    (401, '{"error": "invalid x-api-key"}', AuthenticationFailure),
    (400, '{"error": "Your credit balance is too low"}', InsufficientCredits),
    (429, '{"error": "rate_limit_error"}', RateLimitFailure),
    (529, '{"error": "overloaded_error"}', RateLimitFailure),
    (500, '{"error": "api_error"}', ToolFailure),
])
def test_errors_are_classified(monkeypatch, code, body, error):
    def fail(req, timeout):
        raise HTTPError(req.full_url, code, 'error', {}, io.BytesIO(body.encode()))
    monkeypatch.setattr(anthropic_api, 'urlopen', fail)
    with pytest.raises(error):
        AnthropicMessages._send(anthropic_api.Request('https://example.invalid'))


def test_rejected_request_releases_its_reservation(tmp_path, monkeypatch):
    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent)

    def request(endpoint, payload):
        if endpoint == '/count_tokens':
            return {'input_tokens': 1000}
        raise InsufficientCredits('Your credit balance is too low')
    monkeypatch.setattr(api, 'request', request)
    with pytest.raises(InsufficientCredits):
        api.execute('extraction', 'read', {}, folder, lambda: None)
    assert Budget(tmp_path, 5, .5).summary()['outstanding_reservations_usd'] == 0


def test_models_and_backend_selection(monkeypatch):
    assert resolve_model('anthropic').model == 'claude-sonnet-5-5'
    assert resolve_model('anthropic').api_key_env == 'ANTHROPIC_API_KEY'
    assert resolve_model('anthropic', 'claude-opus-5-5').model == 'claude-opus-5-5'
    with pytest.raises(ValueError, match='model_prices.json'):
        resolve_model('anthropic', 'gpt-6.1-sol')          # an OpenAI model is not an Anthropic model
    with pytest.raises(ValueError, match='model_prices.json'):
        resolve_model('openai', 'claude-sonnet-5-5')
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    with pytest.raises(AuthenticationFailure):
        AnthropicMessages('.', Budget.__new__(Budget), 'claude-sonnet-5-5')


def test_claude_code_subprocess_no_longer_gets_the_openai_key():
    from facade_dspy.backends import claude_tool
    source = open(claude_tool.__file__, encoding='utf-8').read()
    assert "env.pop('OPENAI_API_KEY',None)" in source
