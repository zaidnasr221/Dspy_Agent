"""Issue #173: retry failed pages in the same folder; replay paid OpenAI replies; drop only bad items."""
import pytest

from facade_dspy.backends.budget import Budget
from facade_dspy.backends.openai_api import OpenAIResponses
from facade_dspy.core.queue import WorkQueue
from facade_dspy.core.tool_protocol import ToolFailure
from facade_dspy.contracts.schema import prune, validate
from facade_dspy.core.storage import read
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, page_result, pdf_file


# ---------- --retry-failed / --retry-pages ----------

class FailPages(FakeBackend):
    """A server error (not budget, credits or rate limit) on the first read of the given pages."""
    def __init__(self, calls, pages):
        super().__init__(calls);self.pages = set(pages)

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == 'extraction':
            page = read(folder / 'scope.json')['pdf_page']
            if page in self.pages:
                self.pages.discard(page);self.calls.append(('failed', page))
                raise ToolFailure('OpenAI HTTP 500: server error')
            self.calls.append(('read', page))
        return super().execute(task, prompt, schema, folder, heartbeat)


def run(tmp_path, backend, **options):
    pdf = tmp_path / 'fixture.pdf'
    if not pdf.exists():
        pdf_file(pdf, pages=4)
    return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, pilot_pages=[1],
                                 backend_factory=lambda *_: backend, **options)(pdf_url=pdf.as_uri())


def reads(calls):
    return sorted(page for kind, page in (c for c in calls if isinstance(c, tuple)) if kind == 'read')


def test_failed_pages_are_skipped_until_asked_then_read_in_the_same_folder(tmp_path):
    calls = []
    first = run(tmp_path, FailPages(calls, [2, 3]))
    assert first.coverage['complete_proposal_pages'] == [1, 4]

    calls.clear()
    run(tmp_path, FailPages(calls, []))                         # no flag: no blind paid retry
    assert reads(calls) == []

    calls.clear()
    result = run(tmp_path, FailPages(calls, []), retry_pages=[3])
    assert reads(calls) == [3]                                  # only the page asked for
    assert result.coverage['complete_proposal_pages'] == [1, 3, 4]

    calls.clear()
    result = run(tmp_path, FailPages(calls, []), retry_failed=True)
    assert reads(calls) == [2]                                  # every remaining failure, nothing else
    assert result.coverage['complete_proposal_pages'] == [1, 2, 3, 4]


def test_retry_is_refused_without_a_model_run(tmp_path):
    with pytest.raises(ValueError, match='needs a model run'):
        FacadeExtractionAgent(out=tmp_path / 'run', replay=True, retry_failed=True)


# ---------- OpenAI saved replies ----------

def openai_backend(tmp_path, monkeypatch, sent):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    backend = OpenAIResponses(tmp_path, Budget(tmp_path, 5, .5), 'gpt-6.1-sol')

    def request(endpoint, payload):
        sent.append(endpoint)
        if endpoint == '/input_tokens':
            return {'input_tokens': 100}
        return {'status': 'completed', 'usage': {'input_tokens': 100, 'output_tokens': 10},
                'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{"answer": 1}'}]}]}
    monkeypatch.setattr(backend, 'request', request)
    (tmp_path / 'inputs').mkdir(exist_ok=True)
    (tmp_path / 'inputs' / 'scope.json').write_text('{"page": 1}', encoding='utf-8')
    return backend


def test_same_request_replays_the_paid_reply_at_no_cost(tmp_path, monkeypatch):
    sent = []
    backend = openai_backend(tmp_path, monkeypatch, sent)
    first = backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    assert first['cache_hit'] is False and sent == ['/input_tokens', '']
    second = backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    assert sent == ['/input_tokens', '']                        # nothing sent the second time
    assert second['cache_hit'] is True and second['reported_cost_usd'] == 0
    assert second['output'] == first['output'] and second['raw_response'] == first['raw_response']
    other = backend.execute('extraction', 'a different prompt', {}, tmp_path / 'inputs', lambda: None)
    assert other['cache_hit'] is False                          # a different request is paid


def test_replies_paid_before_the_index_are_found_in_the_ledger(tmp_path, monkeypatch):
    sent = []
    backend = openai_backend(tmp_path, monkeypatch, sent)
    backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    for index in (tmp_path / 'tool_cache').glob('openai-*.json'):
        index.unlink()
    again = backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    assert again['cache_hit'] is True and sent == ['/input_tokens', '']


def test_a_changed_saved_reply_is_refused(tmp_path, monkeypatch):
    sent = []
    backend = openai_backend(tmp_path, monkeypatch, sent)
    first = backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    (tmp_path / first['raw_response']).write_text('{"status": "completed", "output": []}', encoding='utf-8')
    with pytest.raises(ToolFailure, match='changed'):
        backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)


# ---------- drop only the bad item ----------

def messy_page():
    page = page_result(5)
    good = page['nodes'][0]
    page['nodes'].append(dict(good, id='ghost', detail_id='nowhere'))       # its detail is not on the region
    page['nodes'].append(dict(good, id='off', bbox=[.5, .5, 1.4, .6]))      # box off the page
    page['relations'].append(dict(page['relations'][0], target='missing'))  # unknown part
    page['relations'].append(dict(page['relations'][0], target='off'))      # part that was dropped
    page['measurements'].append(dict(page['measurements'][0], subject='missing'))
    page['tables'][0]['rows'].append(dict(page['tables'][0]['rows'][0], bbox=[.9, .2, .1, .3]))
    return page


def test_one_bad_item_no_longer_rejects_the_region():
    with pytest.raises(ValueError):
        validate(messy_page(), 5)                               # before: the whole region failed
    value, notes = prune(messy_page())
    result = validate(value, 5)
    assert [n['id'] for n in result['nodes']] == ['a', 's']     # the good parts are kept
    assert len(result['relations']) == 1 and len(result['measurements']) == 1
    assert len(result['tables'][0]['rows']) == 1
    assert len(notes) == 6 and all(n.startswith('Dropped ') for n in notes)
    assert set(notes) <= set(result['unresolved'])              # each drop becomes an open question


def test_a_clean_region_is_unchanged_and_a_wrong_page_still_fails():
    page = page_result(5)
    value, notes = prune(page)
    assert notes == [] and value == page
    with pytest.raises(ValueError, match='Wrong source page'):
        validate(prune(page_result(5))[0], 6)
