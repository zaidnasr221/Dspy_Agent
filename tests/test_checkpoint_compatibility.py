"""#407: a saved run still loads and resumes with the current code. Each golden run is taken up with --reuse
(not a replay: a model backend is set, and must never be called), twice in the same --out folder, and gives
its published files unchanged. This replaces the stage code pins: a refactor passes as long as old
checkpoints still work; a change meant to alter what a stage stores bumps its STAGE_VERSIONS entry by hand."""

import shutil

import pytest

from cwc_catalogue.extraction.agent import CatalogueAgent
from helpers.golden import CATALOGUES, DELIVERABLES, GOLDEN, expected, pdf

class NoCalls:
    def execute(self, *args):
        raise AssertionError('a saved checkpoint was read again')

@pytest.mark.parametrize('name', sorted(CATALOGUES))
def test_a_saved_run_resumes_without_reading_again(name, tmp_path, monkeypatch):
    # the published files are pinned without the scans' OCR check (test_ocr_check.py), which reads for minutes here
    monkeypatch.setattr('cwc_catalogue.document.source.ocr_engine', lambda: 1 / 0)
    source = pdf(name)
    shutil.copytree(GOLDEN / name / 'run', tmp_path / 'saved')  # the saved run is never written to
    [run] = (tmp_path / 'saved').iterdir()
    for _ in range(2):  # taken up, then resumed in the same --out
        result = CatalogueAgent(
            out=tmp_path / 'out', budget_usd=1, reuse=str(run), backend_factory=lambda *_: NoCalls()
        )(pdf_url=source.as_uri())
    assert result.coverage['status'] == 'processing_finished_with_coverage_report'
    [data] = (tmp_path / 'out').glob('*/data')
    for deliverable in DELIVERABLES:
        produced = (data / f'{deliverable}.json').read_bytes().replace(b'\r\n', b'\n')
        assert produced == expected(name, deliverable), f'{name}: {deliverable}.json changed'
