"""Fixed v2 deliverable contract, including the reviewer projection."""

from pathlib import Path

from facade_dspy.catalogue import deliverables
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.contracts.schema import CatalogueArticle, CatalogueAssembly
from facade_dspy.core.storage import read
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
REVIEW_FIELDS = (*ARTICLE_FIELDS, 'pages', 'relations')
DELIVERABLES = {'article_db.json', 'article_table.json', 'assembly_db.json', 'questions.json', 'review.json'}


def test_database_field_contract():
    fields = list(CatalogueArticle.model_fields)
    assert tuple(name for name in fields if name in ARTICLE_FIELDS) == ARTICLE_FIELDS
    assert {'occurrences', 'sources', 'conflicts', 'evidence_status', 'missing_information'} <= set(fields)
    assert {'relation', 'fastener_assigned', 'participants', 'other'} <= set(CatalogueAssembly.model_fields)


def test_review_projection_contract():
    assert callable(getattr(deliverables, 'review_view', None)), 'review_view is required by section 1.4'
    article = dict.fromkeys(ARTICLE_FIELDS)
    article.update(
        profile_id='TEST-PART',
        profile_role='other',
        article_type='piece',
        role_clarification='Test clip',
        other={},
        occurrences=[{'page': 2}, {'page': 1}],
        conflicts=[],
    )
    adb = {'catalogue': 'Synthetic catalogue', 'articles': [article]}
    sdb = {'catalogue': 'Synthetic catalogue', 'assemblies': []}
    result = deliverables.review_view(adb, sdb)
    assert list(result) == ['catalogue', 'articles']
    assert tuple(result['articles'][0]) == REVIEW_FIELDS
    assert result['articles'][0]['profile_role'] == 'other'
    assert result['articles'][0]['other']['label'] == 'Test clip'
    assert result['articles'][0]['pages'] == [1, 2]
    assert result == deliverables.review_view(adb, sdb)


def test_end_to_end_deliverable_layout(tmp_path):
    source = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(
        out=tmp_path / 'run',
        budget_usd=1,
        backend_factory=lambda *_: FakeBackend([]),
    )(pdf_url=source.as_uri())
    data = Path(result.snapshot_directory) / 'data'
    assert {path.name for path in data.iterdir()} == DELIVERABLES | {'internal'}
    adb, sdb = read(data / 'article_db.json'), read(data / 'assembly_db.json')
    assert read(data / 'review.json') == deliverables.review_view(adb, sdb)
