"""Manufacturer-independent regressions for the v2 plan."""

from pathlib import Path

from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.core.storage import read
from helpers.pipeline import pdf_file
from helpers.relationships import PipelineBackend, semi_section
from facade_dspy.catalogue.assembly import _piece_only
from facade_dspy.document.source import catalogue_support
from facade_dspy.core.storage import dump


def test_supported_fixing_keeps_unknown_engagement_path_as_question(tmp_path):
    class PartialPathBackend(PipelineBackend):
        def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
            result = super().execute(task, prompt, schema, folder, heartbeat)
            if task == 'extraction' and result['output']['extraction']['pdf_page'] == 1:
                fixing = result['output']['extraction']['relations'][0]
                fixing.update(engages_in=None, fixing_evidence='engagement')
            return result

    pdf = pdf_file(tmp_path / 'source.pdf', pages=2)
    run = FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: PartialPathBackend([]))(
        pdf_url=pdf.as_uri()
    )
    data = Path(run.snapshot_directory) / 'data'
    fixed = [r for r in read(data / 'assembly_db.json')['assemblies'] if r['relation'] == 'fixed']
    assert fixed
    assert fixed[0]['fastener_assigned']['engages_in'] is None
    assert 'fastener engagement part not stated' in fixed[0]['missing_information']
    assert any('fastener engagement part not stated' in q['message'] for q in read(data / 'questions.json'))


def test_explicit_support_references_are_not_dropped_by_two_page_cap(tmp_path):
    pdf_file(tmp_path / 'source.pdf', pages=4)
    records = []
    for page in range(1, 5):
        text = 'See page 2. See page 3. See page 4.' if page == 1 else 'Part description'
        records.append(dict(pdf_page=page, printed_page=str(page), native_text=text))
        dump(tmp_path / 'search_ocr_v1' / f'p{page:04}.json', dict(text='', method='native'))
    support = catalogue_support(tmp_path, records, [1])
    assert [item['pdf_page'] for item in support['1']] == [2, 3, 4]


def test_unknown_fwr_retains_spacing_as_unclassified_information():
    spacing = dict(value=120, unit='mm', bound='maximum', condition=None, evidence=[])
    article = dict(article_type=None, spacing=spacing, other={}, missing_information=['article_type'])
    _piece_only(article)
    assert article.get('spacing') is None
    assert article['other']['spacing'] == spacing
    assert 'article_type' in article['missing_information']


def test_printed_piece_values_reach_catalogue_database(tmp_path):
    class PrintedBackend(PipelineBackend):
        def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
            result = super().execute(task, prompt, schema, folder, heartbeat)
            if task == 'extraction' and result['output']['extraction']['pdf_page'] == 1:
                page = result['output']['extraction']
                screw = next(n for n in page['nodes'] if n['id'] == 'sc')
                screw.update(
                    article_id='FASTENER-X',
                    callout='FASTENER-X',
                    article_type='piece',
                    material='steel',
                    finish='zinc plated',
                    color='silver',
                )
                for field, value in [('depth', 12), ('spacing', 120), ('quantity', 2)]:
                    page['measurements'].append(
                        dict(
                            subject='sc',
                            property=field,
                            value=value,
                            unit='mm' if field != 'quantity' else None,
                            datum=None,
                            condition=None,
                            bbox=screw['bbox'],
                            evidence=f'{field} {value}',
                            rail='transom',
                            per='joint' if field == 'quantity' else None,
                        )
                    )
            return result

    pdf = pdf_file(tmp_path / 'source.pdf', pages=2)
    run = FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: PrintedBackend([]))(
        pdf_url=pdf.as_uri()
    )
    rows = read(Path(run.snapshot_directory) / 'data/article_db.json')['articles']
    piece = next(a for a in rows if a['profile_id'] == 'FASTENER-X')
    assert piece['depth']['value'] == 12
    assert piece['spacing']['value'] == 120
    assert piece['edge_spacing']['value'] == 45
    assert piece['edge_spacing']['printed_value'] == 50
    assert piece['quantity']['value'] == 2
    assert piece['material']['value'] == 'steel'
    assert piece['finish']['value'] == 'zinc plated'
    assert piece['color']['value'] == 'silver'
    assert next(a for a in rows if a['profile_id'] == 'PP100')['spacing'] is None


def test_table_rows_and_callouts_share_catalogue_article_and_pages(tmp_path):
    pdf = pdf_file(tmp_path / 'source.pdf', pages=2)
    run = FacadeExtractionAgent(
        out=tmp_path / 'run',
        budget_usd=1,
        backend_factory=lambda *_: PipelineBackend([]),
    )(pdf_url=pdf.as_uri())
    data = Path(run.snapshot_directory) / 'data'
    articles = read(data / 'article_db.json')['articles']
    plate = next(a for a in articles if a['profile_id'] == 'PP100')
    assert {o['page'] for o in plate['occurrences']} == {1, 2}
    assert plate['other']['description']['value'] == 'Pressure plate'
    assert any(a['profile_id'] == '235 918-11.4' for a in articles)
    review = read(data / 'review.json')['articles']
    assert next(a for a in review if a['profile_id'] == 'PP100')['pages'] == [1, 2]


class MixedRetentionBackend(PipelineBackend):
    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        result = super().execute(task, prompt, schema, folder, heartbeat)
        if task == 'extraction' and result['output']['extraction']['pdf_page'] == 1:
            section = semi_section()
            # Only the silicone/glass retention mechanism is recorded, but the
            # same detail also has a pressure-plate fixing and cover insertion.
            section['relations'] = [r for r in section['relations'] if r['predicate'] != 'clamped_by']
            section['details'][0]['system_type'] = 'SG'
            result['output']['extraction'] = section
        return result


def test_relation_system_uses_its_parts_not_the_detail_system(tmp_path):
    pdf = pdf_file(tmp_path / 'source.pdf', pages=2)
    run = FacadeExtractionAgent(
        out=tmp_path / 'run',
        budget_usd=1,
        backend_factory=lambda *_: MixedRetentionBackend([]),
    )(pdf_url=pdf.as_uri())
    outputs = read(Path(run.snapshot_directory) / 'data/internal/detail_outputs.json')
    section = next(item for item in outputs if item['page'] == 1)
    relations = section['assembly_database']
    assert next(r for r in relations if r['relation'] == 'fixed')['system_part'] == 'CC'
    assert next(r for r in relations if r['relation'] == 'insertion')['system_part'] == 'CC'
    assert all(r['system_part'] == 'SG' for r in relations if r['relation'] == 'bonded')
    assert all(r['system_part'] is None for r in relations if r['relation'] == 'supported')
