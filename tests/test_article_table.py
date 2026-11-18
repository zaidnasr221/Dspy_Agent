import json
from pathlib import Path

import jsonschema
import pytest

from facade_dspy.contracts.article_table_schema import ArticleTable
from facade_dspy.output.article_table import build_article_table


@pytest.mark.parametrize(
    ('left', 'right', 'equivalent'),
    [
        (('16mm', None), (16.0, 'mm'), True),
        (('36', None), (36.0, None), True),
        (('5-7', None), ([5.0, 7.0], None), True),
        (('5 - 7', None), ([5.0, 7.0], None), True),
        (('14.5mm', None), ('18.5mm', None), False),
    ],
)
def test_length_conflicts_keep_distinct_values_and_merge_equivalent_evidence(left, right, equivalent):
    from facade_dspy.catalogue.assembly import _pick

    facts = [
        dict(value=v, unit=u, provenance=dict(pdf_page=page), source_header='Shape')
        for page, (v, u) in enumerate([left, right], start=1)
    ]
    chosen, conflicts = _pick(facts, set(), 'printed_size')
    assert bool(conflicts) is not equivalent
    assert [e['page'] for e in chosen['equivalent_evidence']] == ([1, 2] if equivalent else [1])


def test_aliased_size_headers_keep_variant_candidates():
    from facade_dspy.catalogue.articles import for_occurrence

    occurrence = dict(label='Profile', canonical_id='entity:part')

    def candidates(header):
        record = dict(
            profile_id='TEST1',
            record_id='record',
            occurrences=[occurrence],
            table_observations=[
                dict(fields=[dict(header=header, value=f'{v}mm')], provenance={'pdf_page': p})
                for p, v in enumerate((12, 14), start=1)
            ],
        )
        return for_occurrence(record, occurrence, {})['variant_candidates']

    assert candidates('Shape annotation') == candidates('Printed size') == ['TEST1 12 mm', 'TEST1 14 mm']


def article(profile_id='LA026', **fields):
    return dict(
        dict(
            profile_id=profile_id,
            profile_role='toggle',
            article_type='piece',
            occurrences=[dict(occurrence_id='entity:a', detail_id='D1')],
        ),
        **fields,
    )


def measurement(property, value, rail='top', condition='single glazing', page=23, **fields):
    return dict(
        dict(
            property=property,
            value=value,
            rail=rail,
            condition=condition,
            canonical_subject_id='entity:a',
            provenance={'pdf_page': page},
            # export fills a missing length unit with the catalogue's base unit before the table is built.
            unit='mm',
        ),
        **fields,
    )


def project(measurements, articles=None):
    return build_article_table(dict(catalogue='Fixture', articles=articles or [article()]), measurements)


def test_four_rails_symbols_offsets_and_panel_quantity():
    facts = []
    for rail in ('top', 'bottom', 'left', 'right'):
        for bound, value in [('minimum', 100), ('maximum', 'd/2' if rail == 'left' else 150)]:
            facts.append(
                measurement(
                    'edge_spacing',
                    value,
                    rail,
                    bound=bound,
                    source_text='both ends',
                    edge_reference=dict(measured_from='dimension_line', offset=30),
                )
            )
        facts.extend([measurement('spacing', 'd', rail), measurement('quantity', 2, rail, bound='minimum', per='side')])
    data = project(facts, [article(depth=dict(value=60, unit='mm', evidence=[dict(page=23)]))])
    common = dict(
        profile_id='LA026',
        profile_role='toggle',
        article_type='piece',
        condition='single glazing',
        depth=60.0,
        constraint=None,
        spacing=None,
        spacing_bound=None,
        quantity_bound='min',
        material=None,
        finish=None,
        color=None,
        conflicts=[],
        pages=[23],
        spacing_span_rule=None,
        evidence=[],
    )
    wanted = []
    for rail in ('bottom', 'left', 'right', 'top'):
        limits = [130.0, None if rail == 'left' else 180.0]
        edge_rule = dict(x0=[None, 'd/2 + 30'], x1=[None, 'd/2 + 30']) if rail == 'left' else None
        wanted.append(
            dict(
                common,
                rail=rail,
                edge_spacing=dict(x0=limits, x1=limits),
                quantity=2,
                quantity_per='side',
                quantity_source='explicit',
                edge_spacing_rule=edge_rule,
                spacing_rule='d',
                quantity_rule=None,
            )
        )
    wanted.append(
        dict(
            common,
            rail=None,
            edge_spacing=dict(x0=None, x1=None),
            quantity=8,
            quantity_per='panel',
            quantity_source='derived',
            edge_spacing_rule=None,
            spacing_rule=None,
            quantity_rule='2 per side × 4 sides',
        )
    )
    assert data == dict(catalogue='Fixture', articles=wanted, symbol_definitions=[])
    schema = Path(__file__).resolve().parents[1] / 'schemas/article_table.schema.json'
    jsonschema.Draft202012Validator(json.loads(schema.read_text(encoding='utf-8'))).validate(data)
    assert ArticleTable.model_validate(data).model_dump(mode='json', exclude_unset=True) == data


def test_exact_edges_and_max_spacing():
    (result,) = project(
        [
            measurement(
                'edge_spacing', 50, 'transom', source_text='each end', edge_reference={'measured_from': 'rail_end'}
            ),
            measurement('spacing', 300, 'transom', bound='maximum'),
        ],
        [article('X100', profile_role='cleat')],
    )['articles']
    assert result == dict(
        profile_id='X100',
        profile_role='cleat',
        article_type='piece',
        rail='transom',
        condition='single glazing',
        depth=None,
        constraint=None,
        edge_spacing=dict(x0=[50.0, 50.0], x1=[50.0, 50.0]),
        spacing=300.0,
        spacing_bound='max',
        quantity=None,
        quantity_bound=None,
        quantity_per=None,
        quantity_source=None,
        material=None,
        finish=None,
        color=None,
        edge_spacing_rule=None,
        spacing_rule=None,
        spacing_span_rule=None,
        quantity_rule=None,
        conflicts=[],
        pages=[23],
        evidence=[],
    )


def test_conflicts_conditions_units_and_edge_without_rail_end():
    rows = project(
        [
            measurement('depth', 60),
            measurement('depth', 62, page=8),
            measurement('edge spacing', 50),
            measurement('spacing', 1.5, condition='Double glazing', unit='cm'),
        ]
    )['articles']
    double, single = rows
    assert (double['condition'], double['spacing'], double['quantity']) == ('Double glazing', 15.0, None)
    assert single['depth'] is None
    # No rail end shown: the value applies to both ends (#179).
    assert single['edge_spacing'] == dict(x0=[50.0, 50.0], x1=[50.0, 50.0])
    assert single['conflicts'] == ['depth: 62 mm (p8) | 60 mm (p23)']
    assert single['edge_spacing_rule'] is None
    assert single['pages'] == [8, 23]


def test_measurement_string_evidence_uses_provenance_page():
    (row,) = project(
        [measurement('spacing', 120, page=8, evidence='120 mm; see page 99')],
        [
            article(
                material=dict(value='Aluminium', evidence=[dict(page=23)]),
                occurrences=[dict(occurrence_id='entity:a', detail_id='D1', page=51)],
            )
        ],
    )['articles']
    assert row['spacing'] == 120
    assert row['pages'] == [8, 23, 51]


def test_article_table_nulls_article_material_conflict_and_keeps_occurrence_pages():
    (row,) = project(
        [],
        [
            article(
                material=dict(value='EPDM', evidence=[dict(page=49)]),
                occurrences=[dict(page=51), dict(page=53), dict(page=51)],
                conflicts=[
                    'material: {"value": "Rubber"} on page 53',
                    "material: ('Rubber', None)",
                    'suppliers: A (p49) vs B (p53)',
                ],
            )
        ],
    )['articles']
    assert row['material'] is None
    assert row['conflicts'] == ['material: EPDM (p49) | Rubber (p53)']
    assert row['pages'] == [49, 51, 53]


def test_article_table_keeps_occurrence_page_without_measurements():
    (row,) = project([], [article('32374', occurrences=[dict(page=51)])])['articles']
    assert row['pages'] == [51]


@pytest.mark.parametrize(
    ('condition', 'expected'),
    [
        ('single glazing', (150, 'd (p8)')),
        ('triple glazing', (None, 'd: see p8 (depends on double glazing / single glazing)')),
    ],
)
def test_spacing_definition_follows_document_reference(condition, expected):
    from facade_dspy.document.references import find

    facts = [
        measurement('spacing', 'd', condition=condition, evidence='d as defined at page 8'),
        measurement(
            'spacing', 150, page=8, condition='single glazing', datum='d', canonical_subject_id='entity:definition'
        ),
        measurement(
            'spacing', 180, page=8, condition='double glazing', datum='d', canonical_subject_id='entity:definition'
        ),
    ]
    links = find([], [], [], [], [], facts, [{'pdf_page': 8, 'printed_page': '8'}, {'pdf_page': 23}])
    assert links[0]['target_pages'] == [8]
    result = build_article_table(dict(catalogue='Fixture', articles=[article()]), facts, links)['articles'][0]
    assert (result['spacing'], result['spacing_rule']) == expected
    assert result['pages'] == [8, 23]


def test_printed_reference_resolves_to_different_physical_page():
    from facade_dspy.document.references import find

    facts = [measurement('spacing', 'd', evidence='d as defined at page 8; see page 8')]
    links = find([], [], [], [], [], facts, [{'pdf_page': 8}, {'pdf_page': 10, 'printed_page': '8'}, {'pdf_page': 23}])
    assert [(link['status'], link['target_pages']) for link in links] == [('resolved', [10])] * 2


def test_fragmented_rail_measurements_merge_with_shared_quantity_and_offset():
    facts = [
        measurement(
            'edge_spacing',
            100,
            'Top panel edge',
            'Single glazing, left end',
            edge_reference={'rail_end': 'x0', 'offset': None},
        ),
        measurement(
            'edge_spacing', 150, 'top', 'Single glazing, right end', edge_reference={'rail_end': 'x1', 'offset': None}
        ),
        measurement('spacing', 300, 'top', 'single glazing'),
        measurement('quantity', 2, None, 'For each side', per='side'),
        measurement('Offset between piece and fixation datum', 30, 'top'),
    ]
    (row,) = project(facts)['articles']
    assert (row['rail'], row['condition']) == ('top', 'Single glazing')
    assert row['edge_spacing'] == {'x0': [130, 130], 'x1': [180, 180]}
    assert (row['spacing'], row['quantity'], row['quantity_per']) == (300, 2, 'side')
    assert facts[0]['condition'] == 'Single glazing, left end'
    assert facts[0]['edge_reference']['offset'] is None
    facts.append(measurement('Offset between piece and dimension datum', 40, 'top'))
    (ambiguous,) = project(facts)['articles']
    assert ambiguous['edge_spacing'] == {'x0': None, 'x1': None}
    assert ambiguous['conflicts'] == ['edge_spacing_offset: 30 (p23) | 40 (p23)']


def test_unmatched_rail_keeps_printed_text():
    (row,) = project([measurement('spacing', 150, 'Custom Rail')])['articles']
    assert row['rail'] == 'Custom Rail'


def test_all_rail_spacing_applies_to_matching_rail_without_separate_row():
    facts = [
        measurement(
            'edge_spacing',
            100,
            'At Horizontal Upper Edge of panel',
            'Single glazing, left end',
            edge_reference={'rail_end': 'x0'},
        ),
        measurement('edge_spacing', 150, 'top', 'single glazing, right end', edge_reference={'rail_end': 'x1'}),
        measurement('spacing', 'd', 'Panel edge', 'Along horizontal and vertical panel edges'),
        measurement('quantity', 2, None, 'For each side', per='side', bound='minimum'),
    ]
    (row,) = project(facts)['articles']
    assert (row['rail'], row['condition']) == ('top', 'Single glazing')
    assert row['edge_spacing'] == {'x0': [100, 100], 'x1': [150, 150]}
    assert (row['spacing'], row['spacing_rule'], row['quantity']) == (None, 'd', 2)
    (right,) = project([measurement('spacing', 120, 'Fixing at right jamb')])['articles']
    assert right['rail'] == 'right'


def test_notation_matches_alternative_offset_end_and_count_wording():
    facts = [
        measurement(
            'edge spacing', 120, 'upper edge', condition='Single glazing', evidence='First fixing from each-end'
        ),
        measurement('toggle offset', 30, 'upper edge', evidence='toggle offset 30'),
        measurement('quantity', 4, None, condition='Required per EDGE', per='edge'),
    ]
    (row,) = project(facts)['articles']
    assert row['edge_spacing'] == {'x0': [150, 150], 'x1': [150, 150]}
    assert (row['quantity'], row['quantity_per']) == (4, 'side')


def test_article_table_review_checks_numbered_glass_and_piece_layout_rails_without_edits():
    from facade_dspy.output.article_table import article_table_review_questions

    parts = [
        dict(profile_id='TEST-GLASS', profile_role='glass', article_type='parameter', label='Pad'),
        dict(profile_id='TEST-INFILL', profile_role='infill', article_type='parameter', label='Infill'),
        dict(profile_id='TEST-PIECE', profile_role='toggle', article_type='piece', label='Toggle'),
        dict(
            profile_id='TEST-EDGE',
            profile_role='toggle',
            article_type='piece',
            label='Toggle with rail',
            occurrence_id='entity:a',
        ),
    ]
    outputs = [dict(page=23, article_database=parts)]
    questions = list(article_table_review_questions(outputs, [measurement('spacing', 120)], {23}))
    assert [(q['profile_id'], q['message']) for q in questions] == [
        ('TEST-GLASS', 'numbered article given glass role'),
        ('TEST-INFILL', 'numbered article given glass role'),
        ('TEST-PIECE', 'no rail recorded on piece_layout page'),
    ]
    assert [p['profile_role'] for p in parts] == ['glass', 'infill', 'toggle', 'toggle']
    assert len(list(article_table_review_questions(outputs, [], set()))) == 2


def test_article_table_summary_renders_each_page_and_symbolic_spacing():
    from facade_dspy.output.article_table import article_table_summary

    data = project(
        [measurement('spacing', 'd')], [article(occurrences=[dict(occurrence_id='entity:a', detail_id='D1', page=8)])]
    )
    summary = article_table_summary(data)
    assert '## Page 8' in summary and '## Page 23' in summary
    assert summary.count('| LA026 | top | single glazing |  |  | d |') == 2


def test_quantity_count_markers_are_data_driven(monkeypatch):
    from facade_dspy.output import article_table

    assert article_table._quantity({'value': '4pcs'}) == 4
    assert article_table._quantity({'value': 'x 5'}) == 5
    assert article_table._quantity({'value': '1,200 pieces'}) == 1200
    monkeypatch.setattr(article_table, 'COUNT', article_table._count_pattern(['{n} units']))
    assert article_table._quantity({'value': '6 units'}) == 6
    assert article_table._quantity({'value': '4pcs'}) is None


@pytest.mark.parametrize('span', ['n.d', 'm.d', '2d', '3 x d', 'n×d'])
@pytest.mark.parametrize('limit', [150, 'd/2'])
def test_repeat_span_is_separate_and_produces_unevaluated_quantity_rule(span, limit):
    from facade_dspy.output.article_table import article_table_summary

    data = project(
        [
            measurement('edge_spacing', 100, evidence='minimum at each end', bound='minimum'),
            measurement('edge_spacing', limit, evidence='maximum at each end', bound='maximum'),
            measurement('spacing', 'd'),
            measurement('spacing', span),
        ]
    )
    (row,) = data['articles']
    assert (row['spacing_rule'], row['spacing_span_rule'], row['quantity'], row['conflicts']) == ('d', span, None, [])
    assert row['quantity_rule'] == f'(L - {limit} - {limit}) / d + 1 per rail (L = rail length; round up)'
    if isinstance(limit, str):
        assert '100 – d/2' in article_table_summary(data)


def test_unnamed_fixation_count_is_shared_per_rail_with_evidence():
    quote = 'For each side minimum 2 fixation points'
    data = project(
        [measurement('spacing', 'd', 'top', evidence=quote), measurement('spacing', 'd', 'left', evidence=quote)]
    )
    numbered = [r for r in data['articles'] if r['profile_id']]
    fixation = [r for r in data['articles'] if r['profile_id'] is None]
    assert all(r['quantity'] is None for r in numbered)
    assert [
        (
            r['rail'],
            r['profile_role'],
            r['quantity'],
            r['quantity_bound'],
            r['quantity_per'],
            r['quantity_source'],
            r['pages'],
            r['evidence'],
        )
        for r in fixation
    ] == [(rail, 'fixation_point', 2, 'min', 'side', 'explicit', [23], [quote]) for rail in ('left', 'top')]
    ArticleTable.model_validate(data)
    with pytest.raises(ValueError, match='profile_id is required'):
        ArticleTable.model_validate(dict(data, articles=[dict(numbered[0], profile_id=None)]))


def test_distinct_symbolic_spacing_conflict_uses_pages_and_values():
    (row,) = project([measurement('spacing', 'd', unit=None), measurement('spacing', 's', page=24, unit=None)])[
        'articles'
    ]
    assert row['conflicts'] == ['spacing: d (p23) | s (p24)']


def test_layout_formula_preserves_explicit_quantity():
    (row,) = project(
        [
            measurement('edge_spacing', 100, evidence='at both ends'),
            measurement('spacing', 'd'),
            measurement('spacing', 'n.d'),
            measurement('quantity', 3, per='side', bound='minimum'),
        ]
    )['articles']
    assert (row['quantity'], row['quantity_bound'], row['quantity_per'], row['quantity_source']) == (
        3,
        'min',
        'side',
        'explicit',
    )
    assert row['quantity_rule'].startswith('(L - 100 - 100) / d')


@pytest.mark.parametrize('value', ['~ 300', '≈300', 'approx. 300', 'ca. 300', 'nominal 300'])
def test_approximate_spacing_is_numeric_with_bound(value):
    (row,) = project([measurement('spacing', value)])['articles']
    assert (row['spacing'], row['spacing_bound'], row['spacing_rule']) == (300, 'approx', None)


def test_member_rail_offset_and_ends_from_printed_measurement():
    (row,) = project(
        [
            measurement('edge_spacing', 'Secure at 30mm at pressure plate ends', rail=None),
        ]
    )['articles']
    assert row['rail'] == 'pressure plate'
    assert row['edge_spacing'] == {'x0': [30, 30], 'x1': [30, 30]}


@pytest.mark.parametrize(('value', 'per'), [('2 Nos./panel', 'panel'), ('two per side', 'side')])
def test_printed_count_forms_and_scope(value, per):
    (row,) = project([measurement('quantity', value)])['articles']
    assert (row['quantity'], row['quantity_per']) == (2, per)


def test_missing_rail_does_not_drop_shared_count_or_values_without_rail_end():
    from facade_dspy.output.article_table import article_table_value_questions

    data = project([measurement('quantity', 2, rail=None, evidence='For each side minimum two fixation points')])
    (fixation,) = [r for r in data['articles'] if r['profile_role'] == 'fixation_point']
    assert (fixation['rail'], fixation['quantity']) == (None, 2)
    assert list(article_table_value_questions(data))[0]['category'] == 'fixation_points_missing_rail'
    # Two values without a rail end apply to both ends, so they conflict there instead of being dropped (#179).
    data = project([measurement('edge_spacing', n) for n in (40, 50)])
    assert data['articles'][0]['edge_spacing'] == dict(x0=None, x1=None)
    assert any(c.startswith('edge_spacing_x0_min') for c in data['articles'][0]['conflicts'])


def test_shared_numeric_parser_distinguishes_grouping_decimals_and_units():
    from facade_dspy.catalogue.conflicts import claim_text
    from facade_dspy.catalogue.lengths import length_key
    from facade_dspy.knowledge.numbers import cued_lengths, parse_length
    from facade_dspy.output.article_table import _mm

    for text, value in [
        ('1,200 mm', 1200),
        ('1,20 mm', 1.2),
        ('1,200.5 mm', 1200.5),
        ('1 metre max', 1000),
        ('2 inches'.removesuffix('es'), 50.8),
        ('2"', 50.8),
    ]:
        assert _mm(text, None) == value
        assert length_key(text) == ((value,), 'mm')
    assert claim_text({'value': '1,200 MM'}) == '1200 mm'
    assert parse_length('1 metre max') == (1000, 'maximum')
    for text in ('0.6m daN', '200 N', '200 kg', '200 °', '200 Pa'):
        assert _mm(text, None) is None and length_key(text) is None
    assert cued_lengths('150mm start point, 500mm max. span') == [
        ('edge_spacing', 150, None),
        ('spacing', 500, 'maximum'),
    ]
    assert cued_lengths('screws every 300mm') == [('spacing', 300, None)]


def test_bare_do_is_not_a_ditto_mark():
    from facade_dspy.catalogue.conflicts import is_ditto

    assert not is_ditto('DO')
    assert is_ditto('do.') and is_ditto('- do -')


def test_table_size_and_unnumbered_articles(monkeypatch):
    from facade_dspy.catalogue.deliverables import _printed_depth

    bar = article('B200', article_type='bar', depth=None, missing_information=['depth'])
    gasket = article('G300', article_type='parameter', depth=None, missing_information=['depth'])
    for row, size in [(bar, '23.5mm'), (gasket, '5-7')]:
        _printed_depth(
            row,
            [(dict(other=dict(printed_size=dict(value=size, evidence=[dict(kind='table', page=23, text=size)]))), {})],
        )
    assert bar['depth']['value'] == 23.5 and gasket['depth'] is None

    def forbidden(*args, **kwargs):
        raise AssertionError('build_article_table must not read files')

    monkeypatch.setattr('builtins.open', forbidden)
    monkeypatch.setattr(Path, 'read_text', forbidden)
    rows = project([], [bar, gasket, article(None)])['articles']
    assert [(r['profile_id'], r['depth'], r['quantity']) for r in rows] == [('B200', 23.5, None), ('G300', None, None)]


@pytest.mark.parametrize('field', ['printed_size', 'depth', 'edge_spacing', 'spacing'])
@pytest.mark.parametrize(
    ('left', 'right', 'expected'),
    [
        ({'value': '16mm'}, {'value': 16.0, 'unit': 'mm', 'bound': 'exact'}, True),
        ({'value': '5-7'}, {'value': [5.0, 7.0], 'bound': 'interval'}, True),
        ({'value': 14.5}, {'value': 18.5, 'bound': 'exact'}, False),
        ({'value': 16}, {'value': 16, 'bound': 'maximum'}, False),
    ],
)
def test_length_comparison_defaults_bounds(field, left, right, expected):
    from facade_dspy.catalogue.deliverables import _same

    assert _same(left, right, field) is expected
