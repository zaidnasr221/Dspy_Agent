"""A complete but malformed reply is read again, never split; a reply cut short by its size is split,
and a drawing page only through an empty band between its details."""

from pathlib import Path

import pymupdf
import pytest

from facade_dspy.backends.budget import Budget
from facade_dspy.core.storage import read
from facade_dspy.core.tool_protocol import IncompleteRead, MalformedReply, ToolFailure
from facade_dspy.document.source import drawing_cut, split_unit
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file


class Malformed(FakeBackend):
    """Raises MalformedReply on the listed extraction calls (1-based), answers normally otherwise."""

    def __init__(self, calls, bad):
        super().__init__(calls)
        self.bad = bad

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == 'extraction' and self.calls.count('extraction') + 1 in self.bad:
            self.calls.append(task)
            raise MalformedReply('Synthetic invalid JSON')
        return super().execute(task, prompt, schema, folder, heartbeat)


class Truncating(FakeBackend):
    """The whole drawing page (page 1) is cut short by the output limit; every other region fits."""

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == 'extraction' and read(folder / 'scope.json')['unit_id'] == 'p0001:full':
            self.calls.append('truncated')
            raise IncompleteRead('Synthetic output-token limit')
        return super().execute(task, prompt, schema, folder, heartbeat)


def unit_ids(result):
    return [u['unit_id'] for u in read(Path(result.output_directory) / 'units.json')]


def test_invalid_json_once_rereads_the_same_region_without_splitting(tmp_path):
    pdf, calls = pdf_file(tmp_path / 'fixture.pdf'), []
    agent = FacadeExtractionAgent(
        out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Malformed(calls, {1})
    )
    result = agent(pdf_url=pdf.as_uri())
    assert unit_ids(result) == ['p0001:full', 'p0002:full']  # no :1 / :2 children
    assert calls.count('extraction') == 3  # page 1 twice, page 2 once
    assert result.coverage['complete_proposal_pages'] == [1, 2]


def test_invalid_json_twice_leaves_the_job_failed_without_splitting(tmp_path):
    pdf, calls = pdf_file(tmp_path / 'fixture.pdf'), []
    agent = FacadeExtractionAgent(
        out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Malformed(calls, {1, 2})
    )
    result = agent(pdf_url=pdf.as_uri())
    assert unit_ids(result) == ['p0001:full', 'p0002:full']
    assert calls.count('extraction') == 2
    assert result.coverage['status'] == 'pilot_failed_requires_review'


def drawing_pdf(path, boxes, frame=False, pages=1):
    doc = pymupdf.open()
    for n in range(1, pages):  # plain text pages after the drawing (the fake identity cites pages 1 and 2)
        doc.new_page().insert_text((50, 70), f'Demo manufacturer / Demo system / 2026\nPage {n + 1}')
    page = doc.new_page(0)
    w, h = page.rect.width, page.rect.height
    if frame:  # a page frame drawn as four separate lines
        for a, b in [
            ((20, 20), (w - 20, 20)),
            ((w - 20, 20), (w - 20, h - 20)),
            ((w - 20, h - 20), (20, h - 20)),
            ((20, h - 20), (20, 20)),
        ]:
            page.draw_line(a, b)
    for y0, y1 in boxes:
        page.draw_rect(pymupdf.Rect(100, y0 * h, w - 100, y1 * h))
        page.insert_text((110, y0 * h + 20), 'Detail')
    doc.save(path)
    doc.close()
    return path


UNIT = dict(unit_id='p0001:full', pdf_page=1, bbox=[0, 0, 1, 1], depth=0, parent=None, imported=False)


def run_with(tmp_path, *args, **kwargs):
    drawing_pdf(tmp_path / 'source.pdf', *args, **kwargs)
    return tmp_path


def test_drawing_is_cut_through_the_empty_band_between_details(tmp_path):
    cut = drawing_cut(run_with(tmp_path, [(0.1, 0.4), (0.6, 0.9)], frame=True), UNIT)
    assert cut is not None and 0.4 < cut < 0.6
    top, bottom = split_unit(UNIT, cut)
    assert top['bbox'] == [0, 0, 1, cut] and bottom['bbox'] == [0, cut, 1, 1]


def test_band_nearest_the_middle_is_used(tmp_path):
    cut = drawing_cut(run_with(tmp_path, [(0.05, 0.3), (0.35, 0.62), (0.66, 0.95)]), UNIT)
    assert 0.62 < cut < 0.66


def test_one_drawing_over_the_whole_middle_is_not_cut(tmp_path):
    assert drawing_cut(run_with(tmp_path, [(0.1, 0.9)], frame=True), UNIT) is None


def test_truncated_drawing_without_a_band_is_not_split(tmp_path):
    pdf = drawing_pdf(tmp_path / 'fixture.pdf', [(0.1, 0.9)], pages=2)
    calls = []
    agent = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Truncating(calls))
    result = agent(pdf_url=pdf.as_uri())
    assert unit_ids(result) == ['p0001:full', 'p0002:full'] and calls.count('truncated') == 1


def test_truncated_drawing_is_split_between_its_details(tmp_path):
    pdf = drawing_pdf(tmp_path / 'fixture.pdf', [(0.1, 0.4), (0.6, 0.9)], pages=2)
    calls = []
    agent = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Truncating(calls))
    result = agent(pdf_url=pdf.as_uri())
    units = {u['unit_id']: u for u in read(Path(result.output_directory) / 'units.json')}
    assert sorted(units) == ['p0001:full', 'p0001:full:1', 'p0001:full:2', 'p0002:full']
    assert 0.4 < units['p0001:full:1']['bbox'][3] == units['p0001:full:2']['bbox'][1] < 0.6


def test_malformed_reply_is_not_an_incomplete_read():
    assert issubclass(MalformedReply, ToolFailure) and not issubclass(MalformedReply, IncompleteRead)


@pytest.mark.parametrize(
    'mode,error',
    [
        ('malformed', MalformedReply),
        ('bad_schema', MalformedReply),
        ('length', IncompleteRead),
        ('crash', ToolFailure),
        ('missing_finish', ToolFailure),
        ('unfinished_tail', ToolFailure),
    ],
)
def test_opencode_separates_malformed_from_cut_short(tmp_path, monkeypatch, mode, error):
    from facade_dspy.backends.opencode_tool import OpenCode
    from helpers.backends import fake_cli

    monkeypatch.setenv('OPENAI_API_KEY', 'offline-openai-fixture-not-a-real-key')
    folder = tmp_path / 'inputs'
    folder.mkdir()
    for name in ['source.png', 'focus.png']:
        (folder / name).write_bytes(b'offline image fixture')
    backend = OpenCode(tmp_path, Budget(tmp_path, 1, 0.5), command=fake_cli(tmp_path, mode=mode), accept_estimates=True)
    schema = {
        'type': 'object',
        'properties': {'ok': {'type': 'boolean'}},
        'required': ['ok'],
        'additionalProperties': False,
    }
    with pytest.raises(error) as raised:
        backend.execute('extraction', 'Read all images', schema, folder)
    assert type(raised.value) is error


def test_anthropic_reply_without_json_is_malformed(tmp_path, monkeypatch):
    from helpers.anthropic import backend, reply

    api, folder = backend(tmp_path, monkeypatch, [], answer=reply(text='no json here'))
    with pytest.raises(MalformedReply):
        api.execute('extraction', 'read', {}, folder, lambda: None)


def openai_backend(tmp_path, monkeypatch, response):
    from facade_dspy.backends.openai_api import OpenAIResponses

    monkeypatch.setenv('OPENAI_API_KEY', 'offline-test-key')
    api = OpenAIResponses(tmp_path, Budget(tmp_path, 5, 0.5), 'gpt-6.1-sol')
    monkeypatch.setattr(api, 'request', lambda endpoint, payload: {'input_tokens': 100} if endpoint else response)
    folder = tmp_path / 'inputs'
    folder.mkdir(exist_ok=True)
    (folder / 'scope.json').write_text('{}', encoding='utf-8')
    return api, folder


USAGE = {'input_tokens': 100, 'output_tokens': 10}


@pytest.mark.parametrize(
    'response,error',
    [
        (
            dict(
                status='completed',
                usage=USAGE,
                output=[dict(type='message', content=[dict(type='output_text', text='{bad')])],
            ),
            MalformedReply,
        ),
        (
            dict(status='incomplete', usage=USAGE, incomplete_details=dict(reason='max_output_tokens'), output=[]),
            IncompleteRead,
        ),
        (
            dict(status='incomplete', usage=USAGE, incomplete_details=dict(reason='content_filter'), output=[]),
            ToolFailure,
        ),
    ],
)
def test_openai_only_the_output_limit_is_cut_short(tmp_path, monkeypatch, response, error):
    api, folder = openai_backend(tmp_path, monkeypatch, response)
    with pytest.raises(error) as raised:
        api.execute('extraction', 'read', {}, folder, lambda: None)
    assert type(raised.value) is error


@pytest.mark.parametrize(
    'mode,error',
    [
        ('no_structured_output', MalformedReply),
        ('max_tokens', IncompleteRead),
        ('crash', ToolFailure),
        ('is_error', ToolFailure),
    ],
)
def test_claude_code_separates_malformed_cut_short_and_crash(tmp_path, monkeypatch, mode, error):
    """No structured output is a malformed reply; only a max_tokens stop is cut short by size; a crash
    or an error result is a plain failure (never split, never re-read with a larger limit)."""
    from facade_dspy.backends.claude_tool import ClaudeCode
    from helpers.backends import fake_cli

    monkeypatch.setenv('ANTHROPIC_API_KEY', 'offline-anthropic-fixture-not-a-real-key')
    folder = tmp_path / 'inputs'
    folder.mkdir()
    for name in ['source.png', 'focus.png']:
        (folder / name).write_bytes(b'offline image fixture')
    backend = ClaudeCode(
        tmp_path, Budget(tmp_path, 1, 0.5), fake_cli(tmp_path, backend='claude-code', mode=mode), accept_estimates=True
    )
    schema = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok']}
    with pytest.raises(error) as raised:
        backend.execute('extraction', 'Read all images', schema, folder)
    assert type(raised.value) is error


def scanned_pdf(path, pages=2):
    """Page 1 is one full-page image with two details drawn in it (a scan); page 2 is plain text."""
    doc = pymupdf.open()
    picture = pymupdf.open()
    sheet = picture.new_page()
    sheet.draw_rect(pymupdf.Rect(100, 80, 500, 330))
    sheet.draw_rect(pymupdf.Rect(100, 500, 500, 760))
    png = sheet.get_pixmap(dpi=40).tobytes('png')
    page = doc.new_page()
    page.insert_image(page.rect, stream=png)
    for n in range(1, pages):
        doc.new_page().insert_text((50, 70), f'Demo manufacturer / Demo system / 2026\nPage {n + 1}')
    doc.save(path)
    doc.close()
    return path


def test_scanned_page_is_never_cut(tmp_path):
    scanned_pdf(tmp_path / 'source.pdf', pages=1)
    assert drawing_cut(tmp_path, UNIT) is None


def test_region_without_content_is_never_cut(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    doc.save(tmp_path / 'source.pdf')
    doc.close()
    assert drawing_cut(tmp_path, UNIT) is None


def test_truncated_scanned_drawing_is_not_split(tmp_path):
    pdf = scanned_pdf(tmp_path / 'fixture.pdf')
    calls = []
    agent = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Truncating(calls))
    result = agent(pdf_url=pdf.as_uri())
    assert unit_ids(result) == ['p0001:full', 'p0002:full'] and calls.count('truncated') == 1


def test_reader_does_not_pay_again_for_a_crash(tmp_path):
    """whole_page.reader reads again with a larger limit only for a reply cut short by size."""
    import dspy
    from pydantic import BaseModel
    from facade_dspy.whole_page.reader import DrawingAdapter

    class Answer(BaseModel):
        ok: bool

    class Crashing:
        def __init__(self):
            self.tasks = []

        def execute(self, task, prompt, schema, folder, heartbeat):
            self.tasks.append(task)
            raise ToolFailure('Claude Code stopped without a complete response (exit 1)')

    backend = Crashing()
    signature = dspy.Signature(
        {'page': (int, dspy.InputField()), 'answer': (Answer, dspy.OutputField())}, instructions='Read the page.'
    )
    adapter = DrawingAdapter(backend, tmp_path, [])
    with pytest.raises(ToolFailure):
        adapter(None, {}, signature, [], {'page': 1})
    assert backend.tasks == ['review']
