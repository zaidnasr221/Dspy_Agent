from copy import deepcopy
from pathlib import Path

from facade_dspy.output.corrections import reviewed_mirror_article, apply_reviewed_dimensions


SOURCE = '4339d99523962ffc7613c1f99f5e0f415824858ba4469af349a6d1e238f745ff'


def test_export_only_knowledge_preserves_existing_run_without_model_calls(tmp_path):
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from helpers.pipeline import FakeBackend, pdf_file

    source = pdf_file(tmp_path / 'source.pdf', pages=2)
    calls = []

    def run():
        return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
            pdf_url=source.as_uri()
        )

    first = run()
    before = list(calls)
    second = run()
    assert calls == before
    assert first.coverage['complete_proposal_pages'] == second.coverage['complete_proposal_pages']


def test_corrections_live_in_knowledge_not_python_constants():
    root = Path(__file__).parents[1] / 'facade_dspy'
    assert (root / 'knowledge/reviewed_corrections.json').is_file()
    text = (root / 'output' / 'export.py').read_text(encoding='utf-8')
    assert SOURCE not in text and '32477' not in text


def test_reviewed_correction_behavior_is_source_hash_scoped():
    nodes = [
        dict(id='left', article_id='32477', detail_id='d', label='Spandrel profile', bbox=[0.34, 0.58, 0.4, 0.7]),
        dict(id='right', article_id=None, detail_id='d', label='Frame profile', bbox=[0.55, 0.58, 0.68, 0.68]),
    ]
    assert reviewed_mirror_article(SOURCE, 11, nodes) == 'right'
    assert reviewed_mirror_article('different-source', 11, nodes) is None
    measurement = dict(
        canonical_id='m',
        canonical_subject_id='d',
        subject='d',
        property='spandrel back-of-glass to back-of-profile distance',
        value=26,
        unit='mm',
        provenance=dict(pdf_page=8, bbox=[0.1, 0.2, 0.3, 0.4]),
    )
    entities = [dict(id='part', canonical_id='part-id', canonical_detail_id='d', article_id='32477')]
    rows = [deepcopy(measurement)]
    apply_reviewed_dimensions('different-source', rows, entities)
    assert rows == [measurement]
    apply_reviewed_dimensions(SOURCE, rows, entities)
    assert len(rows) == 2 and rows[1]['value'] == 26
    assert rows[1]['canonical_subject_id'] == 'part-id'
    assert rows[1]['property'] == 'depth'
