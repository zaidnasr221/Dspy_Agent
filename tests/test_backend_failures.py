"""Every way a paid call can fail, for both backends: the error raised and what the budget ledger keeps.

Pinned before the two backends shared their request code (#216), so that refactor changes neither."""

import io
import json
import sys
from socket import gaierror
from urllib.error import HTTPError, URLError

import pytest

from facade_dspy.backends.anthropic_api import AnthropicMessages
from facade_dspy.backends.budget import Budget
from facade_dspy.backends.openai_api import OpenAIResponses
from facade_dspy.core.storage import read
from facade_dspy.core.tool_protocol import (
    AuthenticationFailure,
    InsufficientCredits,
    ProviderRejected,
    RateLimitFailure,
)

BACKENDS = {
    'openai': (OpenAIResponses, 'OPENAI_API_KEY', 'gpt-6.2-astra', '/input_tokens'),
    'anthropic': (AnthropicMessages, 'ANTHROPIC_API_KEY', 'claude-sonnet-5-5', '/count_tokens'),
}


def patch_urlopen(monkeypatch, urlopen):
    """Wherever the backends look up urlopen and sleep."""
    for name, module in list(sys.modules.items()):
        if name.startswith('facade_dspy.backends.') and hasattr(module, 'urlopen'):
            monkeypatch.setattr(module, 'urlopen', urlopen)
            monkeypatch.setattr(module, 'sleep', lambda delay: None)


def call(tmp_path, monkeypatch, provider, answer, usage=True):
    cls, key, model, count = BACKENDS[provider]
    monkeypatch.setenv(key, 'test-key')
    api = cls(tmp_path, Budget(tmp_path, 5, 0.5), model)

    def urlopen(req, timeout=300):
        if req.full_url.endswith(count):
            return io.BytesIO(json.dumps({'input_tokens': 1000}).encode())
        return answer(req)

    patch_urlopen(monkeypatch, urlopen)
    folder = tmp_path / 'inputs'
    folder.mkdir(exist_ok=True)
    (folder / 'scope.json').write_text('{}', encoding='utf-8')
    return api.execute('extraction', 'read', {}, folder, lambda: None)


def raising(error):
    def answer(req):
        raise error

    return answer


def ledger(tmp_path):
    return [(row.get('status'), row.get('outcome'), row.get('reason')) for row in read(tmp_path / 'cost_ledger.json')]


def http(code, body):
    return HTTPError('https://api', code, 'error', {}, io.BytesIO(body.encode()))


REJECTED = {
    'openai': 'OpenAI rejected the request before generation',
    'anthropic': 'Anthropic rejected the request before generation',
}


@pytest.mark.parametrize(
    'provider, code, body, error',
    [
        ('openai', 401, '{"error": "bad key"}', AuthenticationFailure),
        ('openai', 429, '{"error": "insufficient_quota"}', InsufficientCredits),
        ('openai', 429, '{"error": "slow down"}', RateLimitFailure),
        ('openai', 500, '{"error": "server"}', ProviderRejected),
        ('anthropic', 403, '{"error": "no access"}', AuthenticationFailure),
        ('anthropic', 402, '{"error": "pay"}', InsufficientCredits),
        ('anthropic', 529, '{"error": "overloaded"}', RateLimitFailure),
        ('anthropic', 400, '{"error": "bad request"}', ProviderRejected),
    ],
)
def test_an_error_status_is_classified_and_releases_the_reservation(tmp_path, monkeypatch, provider, code, body, error):
    with pytest.raises(error) as raised:
        call(tmp_path, monkeypatch, provider, raising(http(code, body)))
    assert str(raised.value).startswith(('OpenAI', 'Anthropic'))
    assert ledger(tmp_path) == [('settled', None, REJECTED[provider])]


@pytest.mark.parametrize('provider', BACKENDS)
@pytest.mark.parametrize('reason', [gaierror('no dns'), ConnectionRefusedError('refused')], ids=['dns', 'refused'])
def test_not_connected_releases_the_reservation(tmp_path, monkeypatch, provider, reason):
    with pytest.raises(URLError):
        call(tmp_path, monkeypatch, provider, raising(URLError(reason)))
    name = 'OpenAI' if provider == 'openai' else 'Anthropic'
    assert ledger(tmp_path) == [('settled', None, f'Could not connect to {name}; nothing was sent')]


@pytest.mark.parametrize('provider', BACKENDS)
def test_a_wrapped_timeout_keeps_the_reservation(tmp_path, monkeypatch, provider):
    with pytest.raises(URLError):
        call(tmp_path, monkeypatch, provider, raising(URLError(TimeoutError('timed out'))))
    name = 'OpenAI' if provider == 'openai' else 'Anthropic'
    assert ledger(tmp_path) == [('reserved', 'sent_without_reply', f'{name} request sent, no reply: timed out')]


@pytest.mark.parametrize('provider', BACKENDS)
def test_a_read_timeout_keeps_the_reservation(tmp_path, monkeypatch, provider):
    with pytest.raises(TimeoutError):
        call(tmp_path, monkeypatch, provider, raising(TimeoutError('read timed out')))
    name = 'OpenAI' if provider == 'openai' else 'Anthropic'
    assert ledger(tmp_path) == [('reserved', 'sent_without_reply', f'{name} request sent, no reply: read timed out')]


@pytest.mark.parametrize('provider', BACKENDS)
@pytest.mark.parametrize('failure', [KeyboardInterrupt, ValueError], ids=['ctrl-c', 'other'])
def test_any_other_stop_keeps_the_reservation(tmp_path, monkeypatch, provider, failure):
    with pytest.raises(failure):
        call(tmp_path, monkeypatch, provider, raising(failure('stop')))
    name = 'OpenAI' if provider == 'openai' else 'Anthropic'
    reason = f'{name} request interrupted: {failure.__name__}'
    assert ledger(tmp_path) == [('reserved', 'sent_without_reply', reason)]


REPLIES = {
    'openai': {
        'status': 'completed',
        'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{}'}]}],
    },
    'anthropic': {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': '{}'}]},
}


@pytest.mark.parametrize('provider', BACKENDS)
def test_a_reply_without_usage_keeps_the_reservation_and_is_saved(tmp_path, monkeypatch, provider):
    answer = lambda req: io.BytesIO(json.dumps(REPLIES[provider]).encode())  # noqa: E731
    result = call(tmp_path, monkeypatch, provider, answer)
    assert result['output'] == {} and result['reported_cost_usd'] is None
    name = 'OpenAI' if provider == 'openai' else 'Anthropic'
    assert ledger(tmp_path) == [('reserved', 'sent_without_reply', f'{name} replied without a usage receipt')]
    [index] = (tmp_path / 'tool_cache').glob(f'{provider}-*.json')
    assert read(tmp_path / read(index)['raw_response']) == REPLIES[provider]


@pytest.mark.parametrize('provider', BACKENDS)
def test_a_dns_failure_is_retried_and_other_failures_are_not(tmp_path, monkeypatch, provider):
    cls, key, model, _ = BACKENDS[provider]
    monkeypatch.setenv(key, 'test-key')
    api = cls(tmp_path, Budget(tmp_path, 5, 0.5), model)
    calls = []

    def urlopen(req, timeout=300):
        calls.append(req.full_url)
        if len(calls) < 3:
            raise URLError(gaierror('no dns'))
        return io.BytesIO(b'{"ok": 1}')

    patch_urlopen(monkeypatch, urlopen)
    assert api.request('', {}) == {'ok': 1} and len(calls) == 3
    calls.clear()

    def reset(req, timeout=300):
        calls.append(req.full_url)
        raise URLError(ConnectionResetError('reset'))

    patch_urlopen(monkeypatch, reset)
    with pytest.raises(URLError):
        api.request('', {})
    assert len(calls) == 1  # the request may have been received: never sent twice
