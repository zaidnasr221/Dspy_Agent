"""Old snapshots are deleted after a successful publish (the current and the previous one stay), and the
results ZIP holds article_table_summary.md and pipeline.log (#190)."""
import shutil
import zipfile
from pathlib import Path

from facade_dspy.cli import zip_results
from facade_dspy.core.storage import read
from facade_dspy.output import publication
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file


def resumed(tmp_path, times):
    """Run the same PDF `times` times on the same --out (the PDF is written once: same bytes, same run)."""
    pdf = tmp_path / 'fixture.pdf'
    if not pdf.exists():
        pdf_file(pdf)
    calls, results = [], []
    for _ in range(times):
        results.append(FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=1,
                                             backend_factory=lambda *_: FakeBackend(calls))(pdf_url=pdf.as_uri()))
    return results


def snapshots(run):
    return sorted(p.name for p in (run / 'snapshots').iterdir())


def test_only_the_current_and_the_previous_snapshot_are_kept(tmp_path):
    results = resumed(tmp_path, 4)
    run = Path(results[-1].output_directory)
    current, previous = Path(results[-1].snapshot_directory), Path(results[-2].snapshot_directory)
    assert snapshots(run) == sorted([current.name, previous.name])
    assert read(run / 'publication.json')['snapshot'] == 'snapshots/' + current.name
    assert (current / 'source.pdf').is_file() and (previous / 'document.json').is_file()


def test_a_snapshot_that_cannot_be_deleted_does_not_fail_the_run(tmp_path, monkeypatch, capsys):
    resumed(tmp_path, 2)
    real = shutil.rmtree

    def locked(path, *args, **kwargs):
        raise PermissionError('file in use')
    monkeypatch.setattr(publication.shutil, 'rmtree', locked)
    results = resumed(tmp_path, 1)
    run = Path(results[-1].output_directory)
    assert results[-1].coverage['complete_proposal_pages'] == [1, 2]
    assert len(snapshots(run)) == 3                              # the oldest one is left for next time
    monkeypatch.setattr(publication.shutil, 'rmtree', real)
    resumed(tmp_path, 1)
    assert len(snapshots(run)) == 2


def test_the_zip_holds_the_markdown_summary_and_the_pipeline_log(tmp_path):
    [result] = resumed(tmp_path, 1)
    run = Path(result.output_directory)
    assert (run.parent / 'pipeline.log').is_file() and not (run / 'pipeline.log').exists()
    with zipfile.ZipFile(zip_results(run, tmp_path / 'results.zip', result.snapshot_directory)) as archive:
        names = archive.namelist()
        assert 'article_table_summary.md' in names and 'pipeline.log' in names
        assert archive.read('pipeline.log') == (run.parent / 'pipeline.log').read_bytes()
