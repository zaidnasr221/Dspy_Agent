"""Every way a paid call can fail, for both backends: the error raised and what the budget ledger keeps.

Pinned before the two backends shared their request code (#216), so that refactor changes neither."""

import io
import json
import sys
from socket import gaierror
from urllib.error import HTTPError, URLError

import pytest

from cwc_catalogue.backends.anthropic_api import AnthropicMessages
from cwc_catalogue.backends.budget import Budget
from cwc_catalogue.backends.openai_api import OpenAIResponses
from cwc_catalogue.core.storage import read
from cwc_catalogue.core.tool_protocol import (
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
        if name.startswith('cwc_catalogue.backends.') and hasattr(module, 'urlopen'):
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
    return api.execute('extraction', 'read', {}, folder)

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

def limited(tmp_path, monkeypatch, provider, failures, headers, body='{"error": "slow down"}'):
    """The backend's calls and waits when the first `failures` requests are rate limited."""
    cls, key, model, _ = BACKENDS[provider]
    monkeypatch.setenv(key, 'test-key')
    api = cls(tmp_path, Budget(tmp_path, 5, 0.5), model)
    calls, waits = [], []
    code = 429 if provider == 'openai' else 529

    def urlopen(req, timeout=300):
        calls.append(req.full_url)
        if len(calls) <= failures:
            raise HTTPError('https://api', code, 'error', headers, io.BytesIO(body.encode()))
        return io.BytesIO(b'{"ok": 1}')

    patch_urlopen(monkeypatch, urlopen)
    monkeypatch.setattr('cwc_catalogue.backends.http.sleep', waits.append)
    return api, calls, waits

@pytest.mark.parametrize('provider', BACKENDS)
def test_a_rate_limit_waits_what_the_provider_asks_then_sends_again(tmp_path, monkeypatch, provider):
    api, calls, waits = limited(tmp_path, monkeypatch, provider, 2, {'retry-after': '3'})
    assert api.request('', {}) == {'ok': 1} and len(calls) == 3
    assert len(waits) == 2 and all(3 <= wait < 4 for wait in waits)

def test_a_rate_limit_reads_milliseconds_first(tmp_path, monkeypatch):
    api, calls, waits = limited(tmp_path, monkeypatch, 'openai', 1, {'retry-after-ms': '1500', 'retry-after': '9'})
    assert api.request('', {}) == {'ok': 1} and 1.5 <= waits[0] < 2.5

@pytest.mark.parametrize('provider', BACKENDS)
def test_a_rate_limit_without_a_named_wait_backs_off_five_times_then_stops(tmp_path, monkeypatch, provider):
    api, calls, waits = limited(tmp_path, monkeypatch, provider, 99, {'retry-after': 'soon'})
    with pytest.raises(RateLimitFailure):
        api.request('', {})
    assert len(calls) == 6 and [int(wait) for wait in waits] == [5, 10, 20, 40, 60]

def test_a_rate_limit_asking_too_long_a_wait_stops_at_once(tmp_path, monkeypatch):
    api, calls, waits = limited(tmp_path, monkeypatch, 'openai', 1, {'retry-after': '3600'})
    with pytest.raises(RateLimitFailure):
        api.request('', {})
    assert len(calls) == 1 and waits == []

def test_an_exhausted_quota_is_not_waited_out(tmp_path, monkeypatch):
    api, calls, waits = limited(tmp_path, monkeypatch, 'openai', 1, {}, body='{"error": "insufficient_quota"}')
    with pytest.raises(InsufficientCredits):
        api.request('', {})
    assert len(calls) == 1 and waits == []

@pytest.mark.parametrize('provider', BACKENDS)
def test_a_paid_call_limited_once_is_reserved_and_settled_once(tmp_path, monkeypatch, provider):
    sent = []

    def answer(req):
        sent.append(1)
        if len(sent) == 1:
            raise http(429 if provider == 'openai' else 529, '{"error": "slow down"}')
        return io.BytesIO(json.dumps(REPLIES[provider]).encode())

    result = call(tmp_path, monkeypatch, provider, answer)
    assert result['output'] == {} and len(sent) == 2 and len(ledger(tmp_path)) == 1
