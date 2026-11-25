"""Issue #173: retry failed pages in the same folder; replay paid OpenAI replies; drop only bad items."""

import pytest

from facade_dspy.backends.budget import Budget
from facade_dspy.backends.openai_api import OpenAIResponses
from facade_dspy.core.tool_protocol import ToolFailure
from facade_dspy.contracts.schema import prune, validate
from facade_dspy.core.storage import read
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, page_result, pdf_file


# ---------- --retry-failed / --retry-pages ----------


class FailPages(FakeBackend):
    """A server error (not budget, credits or rate limit) on the first read of the given pages."""

    def __init__(self, calls, pages):
        super().__init__(calls)
        self.pages = set(pages)

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == 'extraction':
            page = read(folder / 'scope.json')['pdf_page']
            if page in self.pages:
                self.pages.discard(page)
                self.calls.append(('failed', page))
                raise ToolFailure('OpenAI HTTP 500: server error')
            self.calls.append(('read', page))
        return super().execute(task, prompt, schema, folder, heartbeat)


def run(tmp_path, backend, **options):
    pdf = tmp_path / 'fixture.pdf'
    if not pdf.exists():
        pdf_file(pdf, pages=4)
    return FacadeExtractionAgent(
        out=tmp_path / 'run', budget_usd=1, pilot_pages=[1], backend_factory=lambda *_: backend, **options
    )(pdf_url=pdf.as_uri())


def reads(calls):
    return sorted(page for kind, page in (c for c in calls if isinstance(c, tuple)) if kind == 'read')


def test_failed_pages_are_skipped_until_asked_then_read_in_the_same_folder(tmp_path):
    calls = []
    first = run(tmp_path, FailPages(calls, [2, 3]))
    assert first.coverage['complete_proposal_pages'] == [1, 4]

    calls.clear()
    run(tmp_path, FailPages(calls, []))  # no flag: no blind paid retry
    assert reads(calls) == []

    calls.clear()
    result = run(tmp_path, FailPages(calls, []), retry_pages=[3])
    assert reads(calls) == [3]  # only the page asked for
    assert result.coverage['complete_proposal_pages'] == [1, 3, 4]

    calls.clear()
    result = run(tmp_path, FailPages(calls, []), retry_failed=True)
    assert reads(calls) == [2]  # every remaining failure, nothing else
    assert result.coverage['complete_proposal_pages'] == [1, 2, 3, 4]


def test_retry_is_refused_without_a_model_run(tmp_path):
    with pytest.raises(ValueError, match='needs a model run'):
        FacadeExtractionAgent(out=tmp_path / 'run', replay=True, retry_failed=True)


# ---------- OpenAI saved replies ----------


def openai_backend(tmp_path, monkeypatch, sent):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    backend = OpenAIResponses(tmp_path, Budget(tmp_path, 5, 0.5), 'gpt-6.1-sol')

    def request(endpoint, payload):
        sent.append(endpoint)
        if endpoint == '/input_tokens':
            return {'input_tokens': 100}
        return {
            'status': 'completed',
            'usage': {'input_tokens': 100, 'output_tokens': 10},
            'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{"answer": 1}'}]}],
        }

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
    assert sent == ['/input_tokens', '']  # nothing sent the second time
    assert second['cache_hit'] is True and second['reported_cost_usd'] == 0
    assert second['output'] == first['output'] and second['raw_response'] == first['raw_response']
    other = backend.execute('extraction', 'a different prompt', {}, tmp_path / 'inputs', lambda: None)
    assert other['cache_hit'] is False  # a different request is paid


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
    page['nodes'].append(dict(good, id='ghost', detail_id='nowhere'))  # its detail is not on the region
    page['nodes'].append(dict(good, id='off', bbox=[0.5, 0.5, 1.4, 0.6]))  # box off the page
    page['relations'].append(dict(page['relations'][0], target='missing'))  # unknown part
    page['relations'].append(dict(page['relations'][0], target='off'))  # part that was dropped
    page['measurements'].append(dict(page['measurements'][0], subject='missing'))
    page['tables'][0]['rows'].append(dict(page['tables'][0]['rows'][0], bbox=[0.9, 0.2, 0.1, 0.3]))
    return page


def test_one_bad_item_no_longer_rejects_the_region():
    with pytest.raises(ValueError):
        validate(messy_page(), 5)  # before: the whole region failed
    value, notes = prune(messy_page())
    result = validate(value, 5)
    assert [n['id'] for n in result['nodes']] == ['a', 's']  # the good parts are kept
    assert len(result['relations']) == 1 and len(result['measurements']) == 1
    assert len(result['tables'][0]['rows']) == 1
    assert len(notes) == 6 and all(n.startswith('Dropped ') for n in notes)
    assert set(notes) <= set(result['unresolved'])  # each drop becomes an open question


def test_a_clean_region_is_unchanged_and_a_wrong_page_still_fails():
    page = page_result(5)
    value, notes = prune(page)
    assert notes == [] and value == page
    with pytest.raises(ValueError, match='Wrong source page'):
        validate(prune(page_result(5))[0], 6)


# ---------- review of 362b430 ----------


def test_a_duplicated_part_id_drops_what_uses_it_instead_of_relinking():
    """n1 the mullion and n1 the screw: a relation or measurement meant for one must not land on the other."""
    page = page_result(7)
    page['nodes'][1]['id'] = 'a'  # the screw reuses the connector's ID
    page['relations'][0].update(source='a', target='a')
    value, notes = prune(page)
    assert [n['label'] for n in value['nodes']] == ['Fixture connector']
    assert value['relations'] == [] and value['measurements'] == []
    assert any('used twice' in note for note in notes)
    validate(value, 7)


def test_empty_fastener_references_are_not_missing_parts():
    page = page_result(7)
    page['relations'][0].update(engages_in='', fastener_id='', passes_through=[])
    value, notes = prune(page)
    assert len(value['relations']) == 1 and notes == []


class MessyPage(FakeBackend):
    """Extraction replies with good parts plus: a part off the page, a drawing number as article on a
    detail that does not exist, and a relation to the part that will be dropped."""

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        reply = super().execute(task, prompt, schema, folder, heartbeat)
        if task == 'extraction':
            page = reply['output']['extraction']
            box = page['nodes'][0]['bbox']
            page['nodes'] += [
                dict(page['nodes'][0], id='off', bbox=[1.2, 0.1, 1.4, 0.2]),
                dict(page['nodes'][0], id='dwg', article_id='K1234567', detail_id='missing', bbox=box),
            ]
            page['relations'].append(dict(page['relations'][0], target='off'))
        return reply


def test_a_messy_page_completes_through_the_pipeline_with_its_good_parts(tmp_path):
    """Agent-level: removing the prune step from the pipeline makes this region fail."""
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: MessyPage([]))(
        pdf_url=pdf.as_uri()
    )
    assert result.coverage['complete_proposal_pages'] == [1, 2]
    from pathlib import Path

    proposal = read(next((Path(result.output_directory) / 'proposals').glob('*.json')))
    nodes = {n['id']: n for n in proposal['extraction']['nodes']}
    assert set(nodes) == {'a', 's', 'dwg'}  # the part off the page is gone
    assert nodes['dwg']['kind'] == 'drawing_reference' and nodes['dwg']['article_id'] is None
    assert sum('Dropped' in note for note in proposal['extraction']['unresolved']) == 2  # the part and its relation


class OffPage(FakeBackend):
    """Every box of page 2 is off the page on the first read."""

    def __init__(self, calls, bad=True):
        super().__init__(calls)
        self.bad = bad

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        reply = super().execute(task, prompt, schema, folder, heartbeat)
        if task == 'extraction' and self.bad and reply['output']['extraction']['pdf_page'] == 2:
            page = reply['output']['extraction']
            for item in page['details'] + page['nodes'] + page['tables']:
                item['bbox'] = [1.5, 1.5, 1.6, 1.6]
        return reply


def test_a_reply_with_every_box_off_the_page_fails_and_stays_retryable(tmp_path):
    first = run(tmp_path, OffPage([]))
    assert first.coverage['complete_proposal_pages'] == [1, 3, 4]
    result = run(tmp_path, OffPage([], bad=False), retry_pages=[2])
    assert result.coverage['complete_proposal_pages'] == [1, 2, 3, 4]


class SeesFreshRead(FakeBackend):
    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        from facade_dspy.core.tool_protocol import FRESH_READ

        if task == 'extraction':
            self.calls.append((read(folder / 'scope.json')['pdf_page'], FRESH_READ.get()))
        return super().execute(task, prompt, schema, folder, heartbeat)


@pytest.mark.parametrize('fresh', [False, True])
def test_fresh_read_applies_only_to_the_retried_regions(tmp_path, fresh):
    run(tmp_path, FailPages([], [3]))
    calls = []
    run(tmp_path, SeesFreshRead(calls), retry_pages=[3], fresh_read=fresh)
    assert [c for c in calls if isinstance(c, tuple)] == [(3, fresh)]


def test_fresh_read_needs_a_retry():
    with pytest.raises(ValueError, match='--fresh-read'):
        FacadeExtractionAgent(out='unused', budget_usd=1, fresh_read=True)


def test_fresh_read_pays_again_instead_of_replaying_the_saved_reply(tmp_path, monkeypatch):
    from facade_dspy.core.tool_protocol import FRESH_READ

    sent = []
    backend = openai_backend(tmp_path, monkeypatch, sent)
    backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    assert backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)['cache_hit']
    token = FRESH_READ.set(True)
    try:
        again = backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    finally:
        FRESH_READ.reset(token)
    assert not again['cache_hit'] and sent.count('') == 2


def test_retry_pages_uses_physical_page_numbers_past_nine(tmp_path):
    pdf = tmp_path / 'fixture.pdf'
    pdf_file(pdf, pages=12)
    first = run(tmp_path, FailPages([], [11]))
    assert 11 in first.coverage['remaining_pages'] or 11 not in first.coverage['complete_proposal_pages']
    calls = []
    result = run(tmp_path, FailPages(calls, []), retry_pages=[11])
    assert reads(calls) == [11] and 11 in result.coverage['complete_proposal_pages']


@pytest.mark.parametrize('code', [400, 413, 500])
def test_openai_error_status_releases_the_reservation(tmp_path, monkeypatch, code):
    """Same gap as the Anthropic backend (#176): an error status from the provider bills nothing."""
    import io
    from urllib.error import HTTPError
    from facade_dspy.backends import openai_api
    from facade_dspy.core.tool_protocol import ProviderRejected

    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    backend = OpenAIResponses(tmp_path, Budget(tmp_path, 5, 0.5), 'gpt-6.1-sol')

    def urlopen(req, timeout):
        if req.full_url.endswith('/input_tokens'):
            return io.BytesIO(b'{"input_tokens": 100}')
        raise HTTPError(req.full_url, code, 'error', {}, io.BytesIO(b'{"error": {"message": "bad request"}}'))

    monkeypatch.setattr(openai_api, 'urlopen', urlopen)
    (tmp_path / 'inputs').mkdir()
    (tmp_path / 'inputs' / 'scope.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ProviderRejected):
        backend.execute('extraction', 'read', {}, tmp_path / 'inputs', lambda: None)
    assert Budget(tmp_path, 5, 0.5).summary()['outstanding_reservations_usd'] == 0


# ---------- second review of 7457679 ----------


# One case per reference field of a relation (#205): an empty reference never fails the whole region.
@pytest.mark.parametrize(
    'field, value, kept',
    [
        ('passes_through', [''], dict(passes_through=[])),  # the empty entry is removed
        ('participants', [dict(node_id='', role='source'), dict(node_id='a', role='target')], None),
        ('engages_in', '', dict(engages_in='')),  # names no part: accepted as it is
        ('fastener_id', '', dict(fastener_id='')),
        ('source', '', False),  # a relation without one of its two parts is dropped, not the region
        ('target', '', False),
    ],
    ids=['passes_through', 'participant_node_id', 'engages_in', 'fastener_id', 'source', 'target'],
)
def test_an_empty_reference_is_pruned_and_the_region_validates(field, value, kept):
    page = page_result(7)
    page['relations'][0][field] = value
    pruned, notes = prune(page)
    validate(pruned, 7)  # the region no longer fails
    if kept is False:
        assert pruned['relations'] == [] and any('source or target part is empty' in note for note in notes)
        return
    [relation] = pruned['relations']
    if kept is None:
        assert [p['node_id'] for p in relation['participants']] == ['a']
    else:
        assert {k: relation[k] for k in kept} == kept
    if field in ('passes_through', 'participants'):
        assert any('empty part references' in note for note in notes)


class OffPageWithUnknownDetail(OffPage):
    """Every box off the page, plus a part naming a detail that does not exist (normalize moves it
    to its review bucket, whose box is the whole page)."""

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        reply = super().execute(task, prompt, schema, folder, heartbeat)
        if task == 'extraction' and self.bad and reply['output']['extraction']['pdf_page'] == 2:
            page = reply['output']['extraction']
            page['nodes'].append(dict(page['nodes'][0], id='lost', detail_id='nowhere'))
        return reply


def test_a_reply_left_with_only_the_review_bucket_fails(tmp_path):
    first = run(tmp_path, OffPageWithUnknownDetail([]))
    assert 2 not in first.coverage['complete_proposal_pages']
    from pathlib import Path

    attempts = read(Path(first.output_directory) / 'work' / 'attempts.json')
    errors = [a['error']['message'] for a in attempts if isinstance(a.get('error'), dict)]
    assert any('--fresh-read' in error for error in errors)  # the message names the flag that really reads again


class DrawingNumberOffPage(FakeBackend):
    """A part off the page whose article field holds a drawing number."""

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        reply = super().execute(task, prompt, schema, folder, heartbeat)
        if task == 'extraction':
            page = reply['output']['extraction']
            page['nodes'].append(dict(page['nodes'][0], id='dwg', article_id='K1234567', bbox=[1.2, 0.1, 1.4, 0.2]))
        return reply


def test_prune_runs_before_the_drawing_reference_repair(tmp_path):
    """With the old order the repair copied the drawing number of a part that prune then dropped."""
    from pathlib import Path

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(
        out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: DrawingNumberOffPage([])
    )(pdf_url=pdf.as_uri())
    proposal = read(next((Path(result.output_directory) / 'proposals').glob('*.json')))
    assert 'dwg' not in {n['id'] for n in proposal['extraction']['nodes']}
    assert all('K1234567' not in d['drawing_refs'] for d in proposal['extraction']['details'])
