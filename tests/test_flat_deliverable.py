import json
from pathlib import Path

import jsonschema
import pytest

from facade_dspy.contracts.flat_schema import FlatArticleDB
from facade_dspy.output.flat import build_flat


@pytest.mark.parametrize(('left', 'right', 'equivalent'), [
    (('16mm', None), (16.0, 'mm'), True),
    (('36', None), (36.0, None), True),
    (('5-7', None), ([5.0, 7.0], None), True),
    (('5 - 7', None), ([5.0, 7.0], None), True),
    (('14.5mm', None), ('18.5mm', None), False),
])
def test_length_conflicts_keep_distinct_values_and_merge_equivalent_evidence(left, right, equivalent):
    from facade_dspy.catalogue.assembly import _pick

    facts = [dict(value=v, unit=u, provenance=dict(pdf_page=page), source_header='Shape')
             for page, (v, u) in enumerate([left, right], start=1)]
    chosen, conflicts = _pick(facts, set(), 'printed_size')
    assert bool(conflicts) is not equivalent
    assert [e['page'] for e in chosen['equivalent_evidence']] == ([1, 2] if equivalent else [1])


def test_aliased_size_headers_keep_variant_candidates():
    from facade_dspy.catalogue.articles import for_occurrence

    occurrence = dict(label='Profile', canonical_id='entity:part')
    def candidates(header):
        record = dict(profile_id='TEST1', record_id='record', occurrences=[occurrence],
                      table_observations=[
                          dict(fields=[dict(header=header, value=f'{v}mm')], provenance={'pdf_page': p})
                          for p, v in enumerate((12, 14), start=1)])
        return for_occurrence(record, occurrence, {})['variant_candidates']

    assert candidates('Shape annotation') == candidates('Printed size') == ['TEST1 12 mm', 'TEST1 14 mm']


def article(profile_id='LA026', **fields):
    return dict(dict(profile_id=profile_id, profile_role='toggle', article_type='piece',
                     occurrences=[dict(occurrence_id='entity:a', detail_id='D1')]), **fields)


def measurement(property, value, rail='top', condition='single glazing', page=23, **fields):
    return dict(dict(property=property, value=value, rail=rail, condition=condition,
                     canonical_subject_id='entity:a', provenance={'pdf_page': page}), **fields)


def project(measurements, articles=None):
    return build_flat(dict(catalogue='Fixture', articles=articles or [article()]), measurements)


def test_four_rails_symbols_offsets_and_panel_quantity():
    facts = []
    for rail in ('top', 'bottom', 'left', 'right'):
        for bound, value in [('minimum', 100), ('maximum', 'd/2' if rail == 'left' else 150)]:
            facts.append(measurement('edge_spacing', value, rail, bound=bound,
                                     source_text='both ends', edge_reference=dict(
                                         measured_from='dimension_line', offset=30)))
        facts.extend([measurement('spacing', 'd', rail),
                      measurement('quantity', 2, rail, bound='minimum', per='side')])
    data = project(facts, [article(depth=dict(value=60, unit='mm', evidence=[dict(page=23)]))])
    common = dict(profile_id='LA026', profile_role='toggle', article_type='piece',
                  condition='single glazing', depth=60.0, spacing=None, spacing_bound=None,
                  quantity_bound='min', material=None, finish=None, color=None, conflicts=[], pages=[23])
    wanted = []
    for rail in ('bottom', 'left', 'right', 'top'):
        limits = [130.0, None if rail == 'left' else 180.0]
        edge_rule = dict(x0=[None, 'd/2 + 30'], x1=[None, 'd/2 + 30']) if rail == 'left' else None
        wanted.append(dict(common, rail=rail, edge_spacing=dict(x0=limits, x1=limits),
                           quantity=2, quantity_per='side', quantity_source='explicit',
                           edge_spacing_rule=edge_rule, spacing_rule='d', quantity_rule=None))
    wanted.append(dict(common, rail=None, edge_spacing=dict(x0=None, x1=None),
                       quantity=8, quantity_per='panel', quantity_source='derived',
                       edge_spacing_rule=None, spacing_rule=None, quantity_rule='2 per side × 4 sides'))
    assert data == dict(catalogue='Fixture', articles=wanted)
    schema = Path(__file__).resolve().parents[1] / 'schemas/article_db_flat.schema.json'
    jsonschema.Draft202012Validator(json.loads(schema.read_text(encoding='utf-8'))).validate(data)
    assert FlatArticleDB.model_validate(data).model_dump(mode='json') == data


def test_exact_edges_and_max_spacing():
    result, = project([
        measurement('edge_spacing', 50, 'transom', source_text='each end',
                    edge_reference={'measured_from': 'rail_end'}),
        measurement('spacing', 300, 'transom', bound='maximum'),
    ], [article('X100', profile_role='cleat')])['articles']
    assert result == dict(profile_id='X100', profile_role='cleat', article_type='piece', rail='transom',
                          condition='single glazing', depth=None, edge_spacing=dict(x0=[50., 50.], x1=[50., 50.]),
                          spacing=300., spacing_bound='max', quantity=None, quantity_bound=None,
                          quantity_per=None, quantity_source=None, material=None, finish=None,
                          color=None, edge_spacing_rule=None, spacing_rule=None, quantity_rule=None, conflicts=[], pages=[23])


def test_conflicts_conditions_units_and_unknown_end():
    rows = project([
        measurement('depth', 60), measurement('depth', 62, page=8),
        measurement('edge spacing', 50),
        measurement('spacing', 1.5, condition='Double glazing', unit='cm'),
    ])['articles']
    double, single = rows
    assert (double['condition'], double['spacing'], double['quantity']) == ('Double glazing', 15., None)
    assert single['depth'] is None
    assert single['edge_spacing'] == dict(x0=None, x1=None)
    assert single['conflicts'] == ['depth: 60 (p23) vs 62 (p8)']
    assert single['edge_spacing_rule'] == {'unknown_end': '50'}
    assert single['pages'] == [8, 23]


def test_measurement_string_evidence_uses_provenance_page():
    row, = project(
        [measurement('spacing', 120, page=8, evidence='120 mm; see page 99')],
        [article(material=dict(value='Aluminium', evidence=[dict(page=23)]),
                 occurrences=[dict(occurrence_id='entity:a', detail_id='D1', page=51)])],
    )['articles']
    assert row['spacing'] == 120
    assert row['pages'] == [8, 23, 51]


def test_flat_nulls_article_material_conflict_and_keeps_occurrence_pages():
    row, = project([], [article(
        material=dict(value='EPDM', evidence=[dict(page=49)]),
        occurrences=[dict(page=51), dict(page=53), dict(page=51)],
        conflicts=['material: {"value": "Rubber"} on page 53',
                   "material: ('Rubber', None)", 'suppliers: A (p49) vs B (p53)'],
    )])['articles']
    assert row['material'] is None
    assert row['conflicts'] == ['material: EPDM (p49) vs Rubber (p53)']
    assert row['pages'] == [49, 51, 53]


def test_flat_keeps_occurrence_page_without_measurements():
    row, = project([], [article('32374', occurrences=[dict(page=51)])])['articles']
    assert row['pages'] == [51]


@pytest.mark.parametrize(('condition', 'expected'), [
    ('single glazing', (150, 'd (p8)')),
    ('triple glazing', (None, 'd: see p8 (depends on double glazing / single glazing)')),
])
def test_spacing_definition_follows_document_reference(condition, expected):
    from facade_dspy.document.references import find

    facts = [
        measurement('spacing', 'd', condition=condition, evidence='d as defined at page 8'),
        measurement('spacing', 150, page=8, condition='single glazing', datum='d',
                    canonical_subject_id='entity:definition'),
        measurement('spacing', 180, page=8, condition='double glazing', datum='d',
                    canonical_subject_id='entity:definition'),
    ]
    links = find([], [], [], [], [], facts, [{'pdf_page': 8}, {'pdf_page': 23}])
    assert links[0]['target_pages'] == [8]
    result = build_flat(dict(catalogue='Fixture', articles=[article()]), facts, links)['articles'][0]
    assert (result['spacing'], result['spacing_rule']) == expected
    assert result['pages'] == [8, 23]


def test_table_size_and_unnumbered_articles(monkeypatch):
    from facade_dspy.catalogue.deliverables import _printed_depth

    bar = article('B200', article_type='bar', depth=None, missing_information=['depth'])
    gasket = article('G300', article_type='parameter', depth=None, missing_information=['depth'])
    for row, size in [(bar, '23.5mm'), (gasket, '5-7')]:
        _printed_depth(row, [(dict(other=dict(printed_size=dict(
            value=size, evidence=[dict(kind='table', page=23, text=size)]))), {})])
    assert bar['depth']['value'] == 23.5 and gasket['depth'] is None

    def forbidden(*args, **kwargs):
        raise AssertionError('build_flat must not read files')

    monkeypatch.setattr('builtins.open', forbidden)
    monkeypatch.setattr(Path, 'read_text', forbidden)
    rows = project([], [bar, gasket, article(None)])['articles']
    assert [(r['profile_id'], r['depth'], r['quantity']) for r in rows] == [
        ('B200', 23.5, None), ('G300', None, None)]


@pytest.mark.parametrize('field', ['printed_size', 'depth', 'edge_spacing', 'spacing'])
@pytest.mark.parametrize(('left', 'right', 'expected'), [
    ({'value': '16mm'}, {'value': 16.0, 'unit': 'mm', 'bound': 'exact'}, True),
    ({'value': '5-7'}, {'value': [5.0, 7.0], 'bound': 'interval'}, True),
    ({'value': 14.5}, {'value': 18.5, 'bound': 'exact'}, False),
    ({'value': 16}, {'value': 16, 'bound': 'maximum'}, False),
])
def test_length_comparison_defaults_bounds(field, left, right, expected):
    from facade_dspy.catalogue.deliverables import _same

    assert _same(left, right, field) is expected
