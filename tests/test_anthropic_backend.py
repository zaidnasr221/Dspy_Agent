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
from facade_dspy.core.tool_protocol import (
    AuthenticationFailure,
    IncompleteRead,
    InsufficientCredits,
    RateLimitFailure,
    ToolFailure,
)
from helpers.anthropic import backend, reply


def test_one_call_with_images_counted_first_and_exact_reservation(tmp_path, monkeypatch):
    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent)
    result = api.execute('extraction', 'read the page', {'type': 'object'}, folder, lambda: None)
    assert [endpoint for endpoint, _ in sent] == ['/count_tokens', '']  # count, then one call
    message = sent[1][1]
    assert message['model'] == 'claude-sonnet-5-5' and message['max_tokens'] == 32000  # room for default thinking
    assert message['output_config'] == {'effort': 'low'} and 'output_config' not in sent[0][1]
    images = [b for b in message['messages'][0]['content'] if b['type'] == 'image']
    assert len(images) == 2 and images[0]['source']['media_type'] == 'image/png'
    row = read(tmp_path / 'cost_ledger.json')[0]
    assert row['reserved_usd'] == pytest.approx((1000 * 2.0 + 32000 * 10.0) / 1e6)
    assert result['output'] == {'ok': True} and result['backend'] == 'anthropic'
    assert result['reported_cost_usd'] == pytest.approx((1000 * 2.0 + 200 * 10.0) / 1e6)


def test_cost_counts_cache_writes_reads_and_the_long_prompt_tier():
    sonnet = model_prices('anthropic', 'claude-sonnet-5-5')
    usage = {
        'input_tokens': 1000,
        'cache_creation_input_tokens': 2000,
        'cache_read_input_tokens': 3000,
        'output_tokens': 400,
    }
    assert usage_cost(sonnet, usage) == pytest.approx((1000 * 2 + 2000 * 2.5 + 3000 * 0.10 + 400 * 10) / 1e6)
    haiku = model_prices('anthropic', 'claude-haiku-5-5')
    short = {'input_tokens': 50_000, 'output_tokens': 1000}
    long = {'input_tokens': 150_000, 'output_tokens': 1000}
    assert usage_cost(haiku, short) == pytest.approx((50_000 * 0.10 + 1000 * 0.50) / 1e6)
    assert usage_cost(haiku, long) == pytest.approx((150_000 * 0.50 + 1000 * 2.50) / 1e6)


def test_long_prompt_tier_is_reserved_too(tmp_path, monkeypatch):
    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent, model='claude-haiku-5-5', count=120_000)
    api.execute('review', 'check', {}, folder, lambda: None)
    assert read(tmp_path / 'cost_ledger.json')[0]['reserved_usd'] == pytest.approx(
        (120_000 * 0.50 + 16000 * 2.50) / 1e6
    )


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


@pytest.mark.parametrize(
    'code,body,error',
    [
        (401, '{"error": "invalid x-api-key"}', AuthenticationFailure),
        (400, '{"error": "Your credit balance is too low"}', InsufficientCredits),
        (429, '{"error": "rate_limit_error"}', RateLimitFailure),
        (529, '{"error": "overloaded_error"}', RateLimitFailure),
        (500, '{"error": "api_error"}', ToolFailure),
    ],
)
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
    assert Budget(tmp_path, 5, 0.5).summary()['outstanding_reservations_usd'] == 0


def test_models_and_backend_selection(monkeypatch):
    assert resolve_model('anthropic').model == 'claude-sonnet-5-5'
    assert resolve_model('anthropic').api_key_env == 'ANTHROPIC_API_KEY'
    assert resolve_model('anthropic', 'claude-opus-5-5').model == 'claude-opus-5-5'
    with pytest.raises(ValueError, match='model_prices.json'):
        resolve_model('anthropic', 'gpt-6.1-sol')  # an OpenAI model is not an Anthropic model
    with pytest.raises(ValueError, match='model_prices.json'):
        resolve_model('openai', 'claude-sonnet-5-5')
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    with pytest.raises(AuthenticationFailure):
        AnthropicMessages('.', Budget.__new__(Budget), 'claude-sonnet-5-5')


def test_claude_code_subprocess_no_longer_gets_the_openai_key():
    from facade_dspy.backends import claude_tool

    import ast

    tree = ast.parse(open(claude_tool.__file__, encoding='utf-8').read())
    # Read from the syntax tree, so formatting (spaces, line breaks) never matters.
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'pop'
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == 'env'
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == 'OPENAI_API_KEY'
        for node in ast.walk(tree)
    )


# ---------- review of 3b60620 ----------


@pytest.mark.parametrize('code', [400, 404, 413, 500])
def test_an_error_status_releases_the_reservation(tmp_path, monkeypatch, code):
    from facade_dspy.core.tool_protocol import ProviderRejected

    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    api = AnthropicMessages(tmp_path, Budget(tmp_path, 5, 0.5), 'claude-sonnet-5-5')

    def urlopen(req, timeout):
        if req.full_url.endswith('/count_tokens'):
            return io.BytesIO(json.dumps({'input_tokens': 1000}).encode())
        raise HTTPError(req.full_url, code, 'error', {}, io.BytesIO(b'{"error": {"type": "invalid_request_error"}}'))

    monkeypatch.setattr(anthropic_api, 'urlopen', urlopen)
    folder = tmp_path / 'inputs'
    folder.mkdir()
    (folder / 'scope.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ProviderRejected):
        api.execute('extraction', 'read', {}, folder, lambda: None)
    summary = Budget(tmp_path, 5, 0.5).summary()
    assert summary['outstanding_reservations_usd'] == 0 and summary['reported_cost_usd'] == 0


def test_a_timeout_after_sending_keeps_the_reservation(tmp_path, monkeypatch):
    from urllib.error import URLError

    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    api = AnthropicMessages(tmp_path, Budget(tmp_path, 5, 0.5), 'claude-sonnet-5-5')

    def urlopen(req, timeout):
        if req.full_url.endswith('/count_tokens'):
            return io.BytesIO(json.dumps({'input_tokens': 1000}).encode())
        raise URLError(TimeoutError('timed out'))

    monkeypatch.setattr(anthropic_api, 'urlopen', urlopen)
    folder = tmp_path / 'inputs'
    folder.mkdir()
    (folder / 'scope.json').write_text('{}', encoding='utf-8')
    with pytest.raises(URLError):
        api.execute('extraction', 'read', {}, folder, lambda: None)
    budget = Budget(tmp_path, 5, 0.5)
    held = budget.summary()['outstanding_reservations_usd']
    assert held > 0  # held while the run goes on: it may have been billed
    assert read(tmp_path / 'cost_ledger.json')[0]['outcome'] == 'sent_without_reply'
    budget.release_unverified()  # end of the run
    summary = budget.summary()
    assert summary['outstanding_reservations_usd'] == 0
    assert summary['unverified_calls'] == 1 and summary['unverified_reserved_usd'] == pytest.approx(held)


def test_a_read_timeout_while_waiting_is_marked_too(tmp_path, monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    api = AnthropicMessages(tmp_path, Budget(tmp_path, 5, 0.5), 'claude-sonnet-5-5')

    def urlopen(req, timeout):
        if req.full_url.endswith('/count_tokens'):
            return io.BytesIO(json.dumps({'input_tokens': 1000}).encode())
        raise TimeoutError('The read operation timed out')  # not wrapped in URLError

    monkeypatch.setattr(anthropic_api, 'urlopen', urlopen)
    folder = tmp_path / 'inputs'
    folder.mkdir()
    (folder / 'scope.json').write_text('{}', encoding='utf-8')
    with pytest.raises(TimeoutError):
        api.execute('extraction', 'read', {}, folder, lambda: None)
    assert read(tmp_path / 'cost_ledger.json')[0]['outcome'] == 'sent_without_reply'


def test_the_reply_timeout_grows_with_the_output_cap(tmp_path, monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    api = AnthropicMessages(tmp_path, Budget(tmp_path, 5, 0.5), 'claude-sonnet-5-5')
    waits = {}

    def urlopen(req, timeout):
        waits[req.full_url.rsplit('/', 1)[-1]] = timeout
        if req.full_url.endswith('/count_tokens'):
            return io.BytesIO(json.dumps({'input_tokens': 1000}).encode())
        return io.BytesIO(json.dumps(reply()).encode())

    monkeypatch.setattr(anthropic_api, 'urlopen', urlopen)
    folder = tmp_path / 'inputs'
    folder.mkdir()
    (folder / 'scope.json').write_text('{}', encoding='utf-8')
    api.execute('extraction', 'read', {}, folder, lambda: None)
    assert waits == {'count_tokens': 60, 'messages': 120 + 32000 // 40}  # 920 s for the 32000-token cap


def test_a_refusal_has_its_own_error_and_is_not_paid_again(tmp_path, monkeypatch):
    from facade_dspy.core.tool_protocol import FRESH_READ, ModelRefusal

    sent = []
    api, folder = backend(tmp_path, monkeypatch, sent, answer=reply(text='I cannot help with that.', stop='refusal'))
    with pytest.raises(ModelRefusal):
        api.execute('extraction', 'read', {}, folder, lambda: None)
    paid = len(sent)
    with pytest.raises(ModelRefusal):  # the retry replays the saved refusal for free
        api.execute('extraction', 'read', {}, folder, lambda: None)
    assert len(sent) == paid
    token = FRESH_READ.set(True)
    try:
        with pytest.raises(ModelRefusal):  # --fresh-read pays for a new attempt
            api.execute('extraction', 'read', {}, folder, lambda: None)
    finally:
        FRESH_READ.reset(token)
    assert len(sent) > paid


def test_fixing_traces_work_with_any_backend():
    from facade_dspy.pipeline.agent import FacadeExtractionAgent

    agent = FacadeExtractionAgent(out='unused', budget_usd=1, backend='anthropic', trace_fixing_paths=True)
    assert agent.trace_fixing_paths


def test_claude_code_subprocess_environment_has_no_openai_key(tmp_path, monkeypatch):
    """Checks the environment the claude subprocess actually receives, not the source text."""
    import sys
    from facade_dspy.backends.claude_tool import ClaudeCode

    monkeypatch.setenv('ANTHROPIC_API_KEY', 'offline-anthropic-fixture-not-a-real-key')
    monkeypatch.setenv('OPENAI_API_KEY', 'offline-openai-fixture-not-a-real-key')
    seen = tmp_path / 'env.json'
    script = tmp_path / 'fake_claude.py'
    script.write_text(
        f"""import json,os,pathlib,sys
if '--version' in sys.argv:print('2.1.318 (fake CLI, no model)');sys.exit(0)
sys.stdin.read()
pathlib.Path({str(seen)!r}).write_text(json.dumps(sorted(os.environ)))
for i,name in enumerate(['source.png','focus.png']):
 pathlib.Path(name).read_bytes()
 print(json.dumps({{'type':'assistant','message':{{'content':[{{'type':'tool_use','id':str(i),'name':'Read','input':{{'file_path':name}}}}]}}}}))
 print(json.dumps({{'type':'user','message':{{'content':[{{'type':'tool_result','tool_use_id':str(i),'is_error':False,'content':'fixture'}}]}}}}))
print(json.dumps({{'type':'result','is_error':False,'structured_output':{{'ok':True}},'total_cost_usd':0.01,'usage':{{'input_tokens':20,'output_tokens':5}}}}))
""",
        encoding='utf-8',
    )
    folder = tmp_path / 'input'
    folder.mkdir()
    (folder / 'source.png').write_bytes(b'fake')
    (folder / 'focus.png').write_bytes(b'fake')
    backend = ClaudeCode(tmp_path, Budget(tmp_path, 1, 0.5), [sys.executable, str(script)], accept_estimates=True)
    backend.execute('extraction', 'Read the fixture', {'type': 'object'}, folder)
    names = set(json.loads(seen.read_text()))
    assert 'OPENAI_API_KEY' not in names and 'ANTHROPIC_API_KEY' in names


def test_the_run_releases_what_a_timed_out_call_held(tmp_path):
    """Agent level: a call sent without reply holds its reservation until the end of the run, then it is
    released and reported as unverified in cost_summary.json."""
    from pathlib import Path
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from helpers.pipeline import FakeBackend, pdf_file

    class TimesOutOnPage2(FakeBackend):
        def __init__(self, calls, budget):
            super().__init__(calls)
            self.budget = budget

        def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
            if task == 'extraction' and read(folder / 'scope.json')['pdf_page'] == 2:
                attempt = self.budget.reserve('page-2', dict(backend='fake'), amount=0.2)
                self.budget.mark_sent_without_reply(attempt, 'fake timeout')
                raise TimeoutError('The read operation timed out')
            return super().execute(task, prompt, schema, folder, heartbeat)

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(
        out=tmp_path / 'run',
        budget_usd=1,
        reserve_usd=0.1,
        backend_factory=lambda run, budget: TimesOutOnPage2([], budget),
    )(pdf_url=pdf.as_uri())
    summary = read(Path(result.output_directory) / 'cost_summary.json')
    assert summary['outstanding_reservations_usd'] == 0
    assert summary['unverified_calls'] == 1 and summary['unverified_reserved_usd'] == pytest.approx(0.2)
