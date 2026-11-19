"""A bug stops the run with its traceback instead of passing for a skipped page; an expected model failure
still skips the region, and coverage.json says why each region is missing. With --target-pages a pilot
failure stops the run as it does without them (#189)."""

from pathlib import Path

import pytest

from facade_dspy.core.storage import read
from facade_dspy.core.tool_protocol import ReplyRejected, ToolFailure
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file


class FailsOnPage(FakeBackend):
    """Raises the given error when extracting the given page, answers normally otherwise."""

    def __init__(self, calls, page, error):
        super().__init__(calls)
        self.page, self.error, self.pages = page, error, []

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        if task == 'extraction':
            page = read(folder / 'scope.json')['pdf_page']
            self.pages.append(page)
            if page == self.page:
                self.calls.append(task)
                raise self.error
        return super().execute(task, prompt, schema, folder, heartbeat)


def separate_pages(path):
    """Three pages; page 3 shares no article with page 1, so it is not read as page 1's support."""
    import pymupdf

    doc = pymupdf.open()
    for n, text in enumerate(
        ['A100 connector 52 mm; V100 screw', 'A100 connector 52 mm; V100 screw', 'Z900 bracket 80 mm; W300 bolt'], 1
    ):
        doc.new_page().insert_text((50, 70), f'Demo manufacturer / Demo system / 2026\nPage {n}\n{text}')
    doc.save(path)
    doc.close()
    return path


def run(tmp_path, error, page=2, pdf=None, **options):
    pdf, calls, backends = pdf or pdf_file(tmp_path / 'fixture.pdf', pages=2), [], []

    def factory(*_):
        backends.append(FailsOnPage(calls, page, error))
        return backends[-1]

    result = FacadeExtractionAgent(
        out=tmp_path / 'runs', budget_usd=1, pilot_pages=[1], backend_factory=factory, **options
    )(pdf_url=pdf.as_uri())
    return result, backends[-1]


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize(
    'bug',
    [
        KeyError('missing_field'),
        TypeError('NoneType is not subscriptable'),
        AttributeError('no attribute bbox'),
        ValueError('not enough values to unpack (expected 2, got 1)'),  # a plain ValueError is a bug too
        FileNotFoundError(2, 'No such file or directory', 'scope.json'),  # a local OSError is not the network
        UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid start byte'),
    ],
    ids=['KeyError', 'TypeError', 'AttributeError', 'bad unpack', 'FileNotFoundError', 'UnicodeDecodeError'],
)
def test_a_bug_stops_the_run_instead_of_skipping_the_page(tmp_path, bug, workers):
    with pytest.raises(type(bug)):
        run(tmp_path, bug, workers=workers)


def test_a_model_failure_skips_the_region_and_coverage_says_why(tmp_path):
    result, _ = run(tmp_path, ToolFailure('Synthetic provider failure'))
    assert result.coverage['status'] == 'processing_finished_with_coverage_report'
    assert result.coverage['complete_proposal_pages'] == [1]
    assert result.coverage['missing_regions'] == [
        dict(
            pdf_page=2,
            unit_id='p0002:full',
            job_status='failed',
            error_type='ToolFailure',
            error_message='Synthetic provider failure',
        )
    ]
    assert (
        read(Path(result.snapshot_directory) / 'coverage.json')['missing_regions'] == result.coverage['missing_regions']
    )


def test_a_complete_run_has_no_missing_regions(tmp_path):
    result, _ = run(tmp_path, ToolFailure('never raised'), page=99)
    assert result.coverage['missing_regions'] == []


def test_a_pilot_failure_stops_a_target_pages_run(tmp_path):
    result, backend = run(
        tmp_path,
        ToolFailure('Synthetic provider failure'),
        page=1,
        pdf=separate_pages(tmp_path / 'separate.pdf'),
        target_pages=[1, 3],
    )
    assert result.coverage['status'] == 'pilot_failed_requires_review'
    assert backend.pages[-1] == 1 and 3 not in backend.pages  # page 3 is not read (paid) after the pilot failed
    missing = {item['pdf_page']: item for item in result.coverage['missing_regions']}
    assert missing[1]['error_type'] == 'ToolFailure'
    assert missing[3] == dict(pdf_page=3, unit_id='p0003:full', job_status='pending')


@pytest.mark.parametrize(
    'error,kind',
    [
        (__import__('urllib.error').error.URLError(TimeoutError('timed out')), 'NetworkFailure'),
        (TimeoutError('The read operation timed out'), 'NetworkFailure'),
        (ConnectionResetError(104, 'Connection reset by peer'), 'NetworkFailure'),
        (ReplyRejected('Wrong source page'), 'ReplyRejected'),
    ],
    ids=['URLError', 'TimeoutError', 'ConnectionResetError', 'ReplyRejected'],
)
def test_a_network_error_of_the_call_or_a_rejected_reply_skips_the_region(tmp_path, error, kind):
    result, _ = run(tmp_path, error)
    assert result.coverage['status'] == 'processing_finished_with_coverage_report'
    assert result.coverage['complete_proposal_pages'] == [1]
    [missing] = result.coverage['missing_regions']
    assert (missing['pdf_page'], missing['job_status'], missing['error_type']) == (2, 'failed', kind)
