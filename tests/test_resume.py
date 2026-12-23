"""Resuming a run never loses or repeats paid readings, and a target run keeps its pilot review."""

from pathlib import Path

import pytest

import cwc_catalogue.extraction.agent as agent_module
from cwc_catalogue.core.storage import read
from cwc_catalogue.core.tool_protocol import FRESH_READ, IncompleteRead, MalformedReply, ToolFailure
from cwc_catalogue.extraction.agent import CatalogueAgent
from helpers.pipeline import FakeBackend, pdf_file

def _support(monkeypatch):
    plan = {'2': [dict(pdf_page=1, articles=['A100'], reason='article_match')], '3': []}
    monkeypatch.setattr(agent_module, 'catalogue_support', lambda run, pages, targets: plan)

class Failing(FakeBackend):
    """Fails the tasks named in `fails` (a failing page for extraction) while the set holds them."""

    def __init__(self, calls, fails, page=None):
        super().__init__(calls)
        self.fails, self.page = fails, page

    def execute(self, task, prompt, schema, folder):
        if task in self.fails and (self.page is None or read(folder / 'scope.json')['pdf_page'] == self.page):
            self.calls.append(task)
            raise ToolFailure('provider 500')
        return super().execute(task, prompt, schema, folder)

@pytest.mark.parametrize('options', [{}, dict(retry_failed=True)])
def test_a_failed_identity_is_read_again_and_the_regions_read_without_it_stay(tmp_path, options):
    pdf, calls, fails = pdf_file(tmp_path / 'f.pdf'), [], {'identity'}
    run = dict(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Failing(calls, fails))
    first = CatalogueAgent(**run)(pdf_url=pdf.as_uri())
    fails.clear()
    calls.clear()
    second = CatalogueAgent(**run, **options)(pdf_url=pdf.as_uri())
    assert first.coverage['complete_proposal_pages'] == second.coverage['complete_proposal_pages'] == [1, 2]
    assert calls == ['identity']  # the one small call: no page is read, or paid for, again
    published = read(Path(second.snapshot_directory) / 'data/article_db.json')
    assert published['catalogue'] == 'Synthetic fixture catalogue'

def test_a_malformed_reply_is_read_again_fresh(tmp_path):
    seen = []

    class Malformed(FakeBackend):
        def execute(self, task, prompt, schema, folder):
            if task == 'extraction':
                seen.append(FRESH_READ.get())
                if not FRESH_READ.get():  # the saved reply that broke the schema
                    return dict(output={'unit_id': 'x', 'bogus': 1}, reported_cost_usd=0, cache_hit=True)
            return super().execute(task, prompt, schema, folder)

    pdf = pdf_file(tmp_path / 'f.pdf')
    CatalogueAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Malformed([]))(
        pdf_url=pdf.as_uri()
    )
    assert True in seen

def test_a_split_region_is_never_read_whole_again_nor_split_twice(tmp_path):
    class CutShort(FakeBackend):
        def execute(self, task, prompt, schema, folder):
            if task == 'extraction' and read(folder / 'scope.json')['unit_id'] == 'p0002:full':
                self.calls.append('cut short')
                raise IncompleteRead('cut')
            return super().execute(task, prompt, schema, folder)

    pdf, calls = pdf_file(tmp_path / 'f.pdf'), []
    run = dict(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: CutShort(calls))
    CatalogueAgent(**run)(pdf_url=pdf.as_uri())
    calls.clear()
    result = CatalogueAgent(retry_failed=True, **run)(pdf_url=pdf.as_uri())
    ids = [u['unit_id'] for u in read(Path(result.output_directory) / 'units.json')]
    assert len(ids) == len(set(ids)) and 'cut short' not in calls

def test_a_target_run_reviews_its_pilot_with_one_worker_or_several(tmp_path, monkeypatch):
    _support(monkeypatch)
    reviews = []
    for workers in (1, 2):
        pdf, calls = pdf_file(tmp_path / f'f{workers}.pdf', pages=3), []
        result = CatalogueAgent(
            out=tmp_path / f'runs{workers}',
            budget_usd=10,
            target_pages=[2, 3],
            workers=workers,
            backend_factory=lambda r, b: FakeBackend(calls),
        )(pdf_url=pdf.as_uri())
        assert (Path(result.output_directory) / 'pilot_validation.json').exists()
        reviews.append(calls.count('review'))
    assert reviews[0] and reviews[0] == reviews[1]

def test_retrying_a_target_folder_without_its_targets_keeps_its_readings(tmp_path, monkeypatch):
    _support(monkeypatch)
    pdf, calls, fails = pdf_file(tmp_path / 'f.pdf', pages=3), [], {'extraction'}
    run = dict(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Failing(calls, fails, page=3))
    CatalogueAgent(target_pages=[2, 3], **run)(pdf_url=pdf.as_uri())
    fails.clear()
    result = CatalogueAgent(retry_failed=True, **run)(pdf_url=pdf.as_uri())
    assert {2, 3} <= set(result.coverage['complete_proposal_pages'])

def test_an_empty_extra_field_in_the_identity_reply_is_dropped_not_refused(tmp_path):
    class ExtraField(FakeBackend):
        def execute(self, task, prompt, schema, folder):
            reply = super().execute(task, prompt, schema, folder)
            if task == 'identity':
                reply['output']['revision_note'] = None
            return reply

    agent = CatalogueAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda *_: ExtraField([]))
    result = agent(pdf_url=pdf_file(tmp_path / 'f.pdf').as_uri())
    identity = read(Path(result.output_directory) / 'identity.json')
    assert identity['manufacturer_brand'] == 'Demo' and identity['unresolved'] == []

class MalformedIdentity(FakeBackend):
    """The identity reply is malformed the first `times` times."""

    def __init__(self, calls, times):
        super().__init__(calls)
        self.times = times

    def execute(self, task, prompt, schema, folder):
        if task == 'identity' and self.calls.count('identity') < self.times:
            self.calls.append(task)
            raise MalformedReply('not JSON')
        return super().execute(task, prompt, schema, folder)

def _document(tmp_path, calls, times):
    agent = CatalogueAgent(
        out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda *_: MalformedIdentity(calls, times)
    )
    return read(Path(agent(pdf_url=pdf_file(tmp_path / 'f.pdf').as_uri()).output_directory) / 'document.json')

def test_a_malformed_identity_reply_is_read_again_once(tmp_path):
    calls = []
    document = _document(tmp_path, calls, 1)
    assert calls.count('identity') == 2 and document['manufacturer_brand'] == 'Demo' and document['unresolved'] == []

def test_an_identity_that_fails_twice_says_how_it_is_read_again(tmp_path):
    calls = []
    document = _document(tmp_path, calls, 2)
    assert calls.count('identity') == 2 and document['manufacturer_brand'] is None
    assert 'the next run' in document['unresolved'][0] and '--out' not in document['unresolved'][0]

@pytest.mark.parametrize('task', ['relation_check', 'review'])
def test_a_malformed_check_is_read_again_once_like_a_page(tmp_path, task):
    """A check whose reply breaks the schema is never replayed for good: a page would lose its relations, and a
    pilot review would stop the whole run."""
    calls, fresh = [], []

    class Malformed(FakeBackend):
        def execute(self, name, prompt, schema, folder):
            reply = super().execute(name, prompt, schema, folder)
            if name == task:
                fresh.append(FRESH_READ.get())
                if not FRESH_READ.get():  # the saved reply that broke the schema
                    reply['output'].pop('unit_id')
            return reply

    result = CatalogueAgent(
        out=tmp_path / 'runs', budget_usd=10, workers=1, backend_factory=lambda r, b: Malformed(calls)
    )(pdf_url=pdf_file(tmp_path / 'f.pdf').as_uri())
    assert result.coverage['status'] == 'processing_finished_with_coverage_report'
    assert fresh == [False, True] * 2  # both pages: refused once, then read fresh
    details = read(Path(result.snapshot_directory) / 'data/relation_db.json')['details']
    assert sum(len(d['relations']) for d in details) == 2
