"""Offline graph and publication regressions using synthetic PDF evidence."""

from pathlib import Path
import zipfile
import pytest
from cwc_catalogue.cli import zip_results
from cwc_catalogue.extraction.agent import CatalogueAgent, result_path
from cwc_catalogue.core.storage import dump, read
from cwc_catalogue.core.tool_protocol import ToolFailure
from helpers.pipeline import FakeBackend, page_result, pdf_file
import shutil
from cwc_catalogue.output import publication

class GraphFixture(FakeBackend):
    def execute(self, task, prompt, schema, folder):
        reply = super().execute(task, prompt, schema, folder)
        if task == 'extraction':
            result = reply['output']['extraction']
            result['instructions'].append(
                dict(
                    detail_id='d',
                    sequence=1,
                    text='Fit connector',
                    condition=None,
                    article_refs=['A100'],
                    bbox=result['details'][0]['bbox'],
                )
            )
        return reply

def test_graph_keys_connect_across_regions_and_keep_source_ids(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf')
    agent = CatalogueAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda run, budget: GraphFixture([]))
    run = Path(agent(pdf_url=pdf.as_uri()).output_directory)
    data = run / 'data'
    entities = {row['canonical_id']: row for row in read(data / 'internal' / 'entities.json')}
    details = {row['canonical_id']: row for row in read(data / 'internal' / 'details.json')}
    components = {row['canonical_id'] for row in read(data / 'internal' / 'components.json')}
    assert len(entities) == 4  # two whole-page regions x two nodes
    assert entities.keys().isdisjoint(details)
    for entity in entities.values():
        assert details[entity['canonical_detail_id']]['id'] == entity['detail_id']
        assert entity['canonical_component_id'] in components
    for row in read(data / 'internal' / 'relationships.json'):
        assert entities[row['canonical_source_id']]['id'] == row['source']
        assert entities[row['canonical_target_id']]['id'] == row['target']
    for row in read(data / 'internal' / 'measurements.json'):
        assert entities[row['canonical_subject_id']]['id'] == row['subject']
        assert row['provenance']['region_id'] == entities[row['canonical_subject_id']]['provenance']['region_id']
    for row in read(data / 'internal' / 'instructions.json'):
        assert details[row['canonical_detail_id']]['id'] == row['detail_id']
    tables = {row['canonical_id']: row for row in read(data / 'internal' / 'tables.json')}
    for row in read(data / 'internal' / 'table_rows.json'):
        assert tables[row['canonical_table_id']]['id'] == row['original_table_id']

def test_publication_excludes_uncommitted_proposals(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=1)
    agent = CatalogueAgent(out=tmp_path / 'runs', index_only=True)
    first = agent(pdf_url=pdf.as_uri())
    run = Path(first.output_directory)
    unit = read(run / 'units.json')[0]
    orphan = result_path(run, unit)
    dump(
        orphan,
        dict(
            unit=unit,
            extraction=page_result(1),
            metadata=dict(source_sha256=read(run / 'source.json')['source_sha256']),
        ),
    )

    result = agent(pdf_url=pdf.as_uri())
    assert result.coverage['completed_region_proposals'] == 0
    snapshot = Path(result.snapshot_directory)
    assert read(snapshot / 'data/internal/entities.json') == []
    assert orphan.exists()
    with zipfile.ZipFile(zip_results(run, tmp_path / 'published.zip')) as archive:
        assert 'data/article_db.json' in archive.namelist()
        assert not any(name.startswith('proposals/') for name in archive.namelist())

def test_live_publication_ignores_identity_without_a_commit(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf')
    out = tmp_path / 'runs'
    indexed = CatalogueAgent(out=out, index_only=True)(pdf_url=pdf.as_uri())
    run = Path(indexed.output_directory)
    identity = run / 'identity.json'
    dump(identity, dict(read(identity), manufacturer_brand='Uncommitted brand'))
    calls = []
    agent = CatalogueAgent(out=out, budget_usd=10, backend_factory=lambda run, budget: FakeBackend(calls))
    result = agent(pdf_url=pdf.as_uri())
    assert calls.count('identity') == 1
    assert read(Path(result.snapshot_directory) / 'document.json')['manufacturer_brand'] == 'Demo'
    assert read(Path(indexed.snapshot_directory) / 'document.json')['manufacturer_brand'] is None
    assert read(run / 'work' / 'progress.json')['by_stage']['document_identity'] == {'completed': 1}

def test_failed_export_preserves_last_snapshot(tmp_path, monkeypatch):
    from cwc_catalogue.output import export as exports

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=1)
    agent = CatalogueAgent(out=tmp_path / 'runs', index_only=True)
    first = agent(pdf_url=pdf.as_uri())
    run = Path(first.output_directory)
    pointer = (run / 'publication.json').read_bytes()
    previous = Path(first.snapshot_directory)
    before = (previous / 'data/article_db.json').read_bytes()

    def fail(*args, **kwargs):
        raise RuntimeError('synthetic export interruption')

    monkeypatch.setattr(exports, 'dump', fail)
    with pytest.raises(RuntimeError, match='synthetic export interruption'):
        agent(pdf_url=pdf.as_uri())
    assert (run / 'publication.json').read_bytes() == pointer
    assert (previous / 'data/article_db.json').read_bytes() == before

# Old snapshots are deleted after a successful publish (the current and the previous one stay), and the
# results ZIP holds pipeline.log (#190).

def resumed(tmp_path, times):
    """Run the same PDF `times` times on the same --out (the PDF is written once: same bytes, same run)."""
    pdf = tmp_path / 'fixture.pdf'
    if not pdf.exists():
        pdf_file(pdf)
    calls, results = [], []
    for _ in range(times):
        results.append(
            CatalogueAgent(out=tmp_path / 'runs', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
                pdf_url=pdf.as_uri()
            )
        )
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
    assert len(snapshots(run)) == 3  # the oldest one is left for next time
    monkeypatch.setattr(publication.shutil, 'rmtree', real)
    resumed(tmp_path, 1)
    assert len(snapshots(run)) == 2

def test_the_zip_holds_the_pipeline_log(tmp_path):
    [result] = resumed(tmp_path, 1)
    run = Path(result.output_directory)
    assert (run.parent / 'pipeline.log').is_file() and not (run / 'pipeline.log').exists()
    with zipfile.ZipFile(zip_results(run, tmp_path / 'results.zip', result.snapshot_directory)) as archive:
        names = archive.namelist()
        assert 'pipeline.log' in names
        assert archive.read('pipeline.log') == (run.parent / 'pipeline.log').read_bytes()

def test_deliverables_that_cannot_be_built_are_the_status_of_the_run(tmp_path, monkeypatch):
    """The readings are kept, so the run is not lost; but an empty database is never reported as a finished one."""
    from cwc_catalogue.postprocess import deliverables

    def broken(*args):
        raise ValueError('Assembly participants missing')

    monkeypatch.setattr(deliverables, 'build', broken)
    result = CatalogueAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: FakeBackend([]))(
        pdf_url=pdf_file(tmp_path / 'f.pdf').as_uri()
    )
    assert result.coverage['status'] == 'deliverables_failed'
    assert result.coverage['deliverables_error'] == 'Assembly participants missing'
    assert result.coverage['complete_proposal_pages'] == [1, 2]

def test_relations_left_unchecked_are_counted_by_page(tmp_path):
    class NoCheck(FakeBackend):
        def execute(self, task, prompt, schema, folder):
            if task == 'relation_check' and read(folder / 'scope.json')['pdf_page'] == 2:
                raise ToolFailure('provider 500')
            return super().execute(task, prompt, schema, folder)

    result = CatalogueAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: NoCheck([]))(
        pdf_url=pdf_file(tmp_path / 'f.pdf').as_uri()
    )
    assert result.coverage['relations_not_checked'] == [dict(pdf_page=2, relations=1)]
