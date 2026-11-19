"""Fixed v2 deliverable contract."""

from pathlib import Path

from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.contracts.schema import CatalogueArticle, CatalogueAssembly
from helpers.pipeline import FakeBackend, pdf_file


ARTICLE_FIELDS = (
    'profile_id',
    'profile_role',
    'article_type',
    'depth',
    'constraint',
    'edge_spacing',
    'spacing',
    'quantity',
    'material',
    'finish',
    'color',
    'other',
)
DELIVERABLES = {'article_db.json', 'article_table.json', 'assembly_db.json', 'questions.json'}


def test_database_field_contract():
    fields = list(CatalogueArticle.model_fields)
    assert tuple(name for name in fields if name in ARTICLE_FIELDS) == ARTICLE_FIELDS
    assert {'occurrences', 'sources', 'conflicts', 'evidence_status', 'missing_information'} <= set(fields)
    assert {'relation', 'fastener_assigned', 'participants', 'other'} <= set(CatalogueAssembly.model_fields)


def test_end_to_end_deliverable_layout(tmp_path):
    source = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(
        out=tmp_path / 'run',
        budget_usd=1,
        backend_factory=lambda *_: FakeBackend([]),
    )(pdf_url=source.as_uri())
    data = Path(result.snapshot_directory) / 'data'
    assert {path.name for path in data.iterdir()} == DELIVERABLES | {'internal'}
