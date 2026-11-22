"""Output contract (ARTICLE / ASSEMBLY databases) and the new Stage 1 relation fields."""

from copy import deepcopy
import pytest
from facade_dspy.knowledge import rules
from facade_dspy.contracts.schema import PageResult, validate, validate_output
from helpers.contracts import BOX, SRC, detail
from pathlib import Path
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.contracts.schema import CatalogueArticle, CatalogueAssembly
from helpers.pipeline import FakeBackend, pdf_file
from facade_dspy.catalogue.assembly import _edge
from facade_dspy.catalogue.catalogue_databases import _edge_distance
from facade_dspy.output.relationship_status import relationship_status
from facade_dspy.knowledge.rules import detail_system
from facade_dspy.contracts.schema import EdgeSpacing, Measurement, Relation


def test_valid_detail_output_passes():
    out = validate_output(detail())
    assert out['assembly_database'][0]['fastener_assigned']['engages_in'] == 'A2'


def test_fastener_only_on_fixed_relation():
    bad = detail()
    bad['assembly_database'][0]['relation'] = 'clamped'
    with pytest.raises(ValueError, match="only allowed when relation is 'fixed'"):
        validate_output(bad)


def test_other_needs_clarification_and_visual_needs_reason():
    bad = detail()
    bad['assembly_database'][0]['relation'] = 'other'
    bad['assembly_database'][0]['fastener_assigned'] = None
    with pytest.raises(ValueError, match='relation_clarification'):
        validate_output(bad)
    bad = detail()
    bad['article_database'][2]['inference_reason'] = None
    with pytest.raises(ValueError, match='inference_reason'):
        validate_output(bad)


def test_semi_sg_needs_system_part_and_unknown_article_rejected():
    bad = detail(system=dict(type='semi-SG', evidence=['toggle', 'pressure plate'], evidence_status='explicit'))
    with pytest.raises(ValueError, match='system_part'):
        validate_output(bad)
    ok = deepcopy(bad)
    ok['assembly_database'][0]['system_part'] = 'CC'
    validate_output(ok)
    bad = detail()
    bad['assembly_database'][0]['participants'][1]['article'] = 'NOT_IN_DATABASE'
    with pytest.raises(ValueError, match='unknown article'):
        validate_output(bad)


def test_edge_spacing_keeps_printed_value_and_offset():
    value = detail()
    value['article_database'][2]['edge_spacing'] = dict(
        value=60,
        unit='mm',
        printed_value=50,
        offset_applied='added',
        evidence=SRC,
        edge_reference=dict(rail_end='x0', measured_from='dimension_line', offset=10, offset_unit='mm'),
    )
    out = validate_output(value)
    assert out['article_database'][2]['edge_spacing']['printed_value'] == 50


def page(**rel):
    relation = dict(source='a', predicate='fastened_by', target='s', basis='drawing_reading', condition=None, bbox=BOX)
    relation.update(rel)
    return dict(
        pdf_page=1,
        page_kind='detail',
        details=[dict(id='d', title='t', drawing_refs=[], bbox=BOX)],
        nodes=[
            dict(
                id=i,
                detail_id='d',
                article_id=None,
                kind='part',
                label=i,
                material=None,
                quantity=None,
                callout=None,
                bbox=BOX,
            )
            for i in ('a', 's', 'm')
        ],
        relations=[relation],
        measurements=[],
        tables=[],
        instructions=[],
        unresolved=[],
    )


def test_stage1_relation_fastener_path_must_reference_nodes():
    assert validate(page(predicate='fixed_to', passes_through=['a'], engages_in='m'), 1)
    with pytest.raises(ValueError, match='fastener path'):
        validate(page(predicate='fixed_to', engages_in='missing'), 1)
    # A missing clarification never fails the region; it keeps the relationship out of the graph.
    from facade_dspy.output.relationship_status import relationship_status

    relation = validate(page(predicate='contacts'), 1)['relations'][0]
    node = dict(kind='part', bbox=BOX, detail_id='d')
    assert 'other_relation_without_clarification' in relationship_status(relation, node, node | dict(), False)[1]


def test_new_fields_are_optional_for_existing_stage1_output():
    assert validate(page(relation_type='fixed'), 1)['relations'][0]['relation_type'] == 'fixed'  # saved replies
    assert 'relation_type' not in PageResult.model_json_schema()['$defs']['Relation']['properties']  # not asked


def test_drawing_id_patterns_come_from_rules_not_schema(monkeypatch):
    value = page()
    value['nodes'][0]['article_id'] = 'XYZ-123'
    assert validate(value, 1)
    monkeypatch.setattr(rules, 'DRAWING_REFERENCE_PATTERNS', (r'XYZ-\d+',))
    with pytest.raises(ValueError, match='Drawing ID'):
        validate(value, 1)


# Fixed v2 deliverable contract.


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
DELIVERABLES = {'article_db.json', 'assembly_db.json', 'questions.json'}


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


# Independent acceptance cases for the published engineering JSON contracts.


def test_edge_distance_carries_rail_datum_bound_and_source():
    box = [0.1, 0.2, 0.3, 0.4]
    raw = dict(
        subject='screw-2',
        property='edge_spacing',
        value=40,
        unit='mm',
        datum='second screw centre',
        condition='wide transom',
        bbox=box,
        evidence='MAX 40',
        rail='lower transom rail',
        bound='maximum',
        edge_reference=dict(rail_end='x1', measured_from='dimension_line', offset=-5, offset_unit='mm'),
    )
    for unit, expected in [('mm', 35), (None, None)]:
        fact = Measurement.model_validate(dict(raw, unit=unit)).model_dump()
        fact['provenance'] = dict(pdf_page=42, bbox=box)
        result = EdgeSpacing.model_validate(_edge(_edge_distance(fact)))
        assert (result.value, result.printed_value, result.rail, result.datum, result.bound) == (
            expected,
            40,
            raw['rail'],
            raw['datum'],
            'maximum',
        )
        assert result.evidence[0].page == 42 and result.evidence[0].bbox == box


def test_glass_retention_is_generic_and_alignment_cannot_publish():
    box = [0.1, 0.2, 0.3, 0.4]
    glass = dict(id='infill', detail_id='section', kind='glass', bbox=box)
    plate = dict(id='plate', detail_id='section', kind='pressure plate', bbox=box)
    legacy = Relation(
        source='infill',
        target='plate',
        predicate='clamped_by',
        basis='drawing_reading',
        condition=None,
        bbox=box,
        evidence='Plate clamps outer face of glass',
    ).model_dump()
    assert relationship_status(legacy, glass, plate, False, verification='supported')[0] == 'proposed'
    for manufacturer in ('Example Curtain Systems', 'Another Profile Supplier'):
        parts = [dict(node, manufacturer=manufacturer) for node in (glass, plate)]
        assert detail_system(parts)['type'] is None
        assert detail_system(parts, [dict(legacy, graph_eligible=True)])['type'] == 'CC'
    alignment = dict(legacy, predicate='fixed_to', fixing_evidence='alignment')
    status, reasons = relationship_status(alignment, glass, plate, False, verification='supported')
    assert status == 'unresolved' and 'fixing_engagement_not_established' in reasons
