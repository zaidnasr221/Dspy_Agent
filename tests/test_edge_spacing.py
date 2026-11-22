"""#179: one edge_spacing calculation for article_db, article_table, assembly and dspy_steps."""

import pytest
from facade_dspy.catalogue.assembly import _edge
from facade_dspy.catalogue.catalogue_databases import _edge_distance
from facade_dspy.catalogue.edge_spacing import catalogue_unit, edge_ends, edge_to_centre
from facade_dspy.extraction import dspy_steps
from facade_dspy.output.article_table import _edges, link_edge_offsets
from test_article_table import measurement, project
from facade_dspy.document.dimension_geometry import dimension_bars, profile_owners


def _fact(value, unit, rail_end, offset, offset_unit):
    return dict(
        property='edge_spacing',
        value=value,
        unit=unit,
        edge_reference=dict(rail_end=rail_end, measured_from='dimension_line', offset=offset, offset_unit=offset_unit),
        provenance={'pdf_page': 1},
    )


def _table(fact):
    row = dict(conflicts=[], edge_spacing=dict(x0=None, x1=None), edge_spacing_rule=None)
    _edges(row, [fact])
    return row


# The three rows of the issue: printed value, offset, rail end -> E/C in mm, calculation status.
ISSUE_TABLE = [
    ((50, 'mm', None, 12, 'mm'), 62, ['x0', 'x1'], 'end_to_centre'),
    ((50, 'mm', 'x0', 1.2, 'cm'), 62, ['x0'], 'end_to_centre'),
    # Negative E/C is illogical: the result (not the inputs) takes its absolute value and is reviewed.
    ((5, 'mm', 'x0', -12, 'mm'), 7, ['x0'], 'end_to_centre_abs'),
]


@pytest.mark.parametrize('printed, expected, ends, status', ISSUE_TABLE)
def test_article_db_and_article_table_give_the_same_number(printed, expected, ends, status):
    fact = _fact(*printed)
    db = _edge_distance(fact)
    row = _table(fact)
    assert (db['value'], db['calculation_status']) == (expected, status)
    for end in ('x0', 'x1'):
        assert row['edge_spacing'][end] == ([expected, expected] if end in ends else None)


def test_offset_sign_is_its_direction_and_both_units_are_converted():
    reference = dict(measured_from='dimension_line', offset=-1, offset_unit='cm')
    assert edge_to_centre(150, 'mm', reference) == dict(value=140, offset_applied='subtracted', abs_corrected=False)
    assert edge_to_centre(15, 'cm', dict(reference, offset=1)) == dict(
        value=160, offset_applied='added', abs_corrected=False
    )
    # An offset without its own unit takes the value's unit.
    assert edge_to_centre(2, 'in', dict(reference, offset=1, offset_unit=None))['value'] == pytest.approx(76.2)
    assert edge_to_centre(50, 'mm', dict(measured_from='rail_end', offset=12))['value'] == 50
    # Inputs keep their signs; only a negative result is made positive and flagged.
    assert edge_to_centre(-50, 'mm', {}) == dict(value=50, offset_applied='none', abs_corrected=True)
    assert edge_to_centre(5, 'mm', dict(reference, offset=-12, offset_unit='mm'))['value'] == 7


@pytest.mark.parametrize(
    'value, unit, reference',
    [
        (50, None, {}),  # no unit printed and none filled from the catalogue
        (50, 'furlong', {}),  # unknown unit
        (50, 'mm', dict(measured_from='dimension_line', offset=None)),  # dimension line without its offset
    ],
)
def test_unresolvable_readings_are_none(value, unit, reference):
    assert edge_to_centre(value, unit, reference) is None


def test_missing_rail_end_applies_to_both_ends():
    assert edge_ends({}) == ['x0', 'x1'] and edge_ends(dict(rail_end='x1')) == ['x1']


def test_assembly_reports_the_offset_the_calculation_applied():
    resolved = _edge(dict(_edge_distance(_fact(50, 'mm', 'x0', 1.2, 'cm')), provenance={'pdf_page': 1}))
    assert (resolved['value'], resolved['unit'], resolved['printed_value'], resolved['offset_applied']) == (
        62,
        'mm',
        50,
        'added',
    )
    negative = _edge(dict(_edge_distance(_fact(5, 'mm', 'x0', -12, 'mm')), provenance={'pdf_page': 1}))
    assert (negative['value'], negative['offset_applied']) == (7, 'subtracted')


def test_catalogue_unit_is_read_from_the_first_pages_else_mm():
    assert catalogue_unit({1: 'Cover', 2: 'Note: All dimensions are in  MM unless stated'}) == ('mm', 2)
    assert catalogue_unit({1: 'all dimensions in inch'}) == ('inch', 1)
    assert catalogue_unit({1: 'All dimensions in inches'}) == ('inch', 1)  # plural
    assert catalogue_unit({2: 'all dimensions are in millimetres'}) == ('millimetre', 2)  # either spelling
    assert catalogue_unit({1: 'dimensions in metres'}) == ('metre', 1)
    assert catalogue_unit({1: 'Cover', 9: 'all dimensions in cm'}) == ('mm', None)  # beyond the first pages
    assert catalogue_unit({1: 'dimensions in mmx'}) == ('mm', None)  # not a unit
    assert catalogue_unit({}) == ('mm', None)


def _reading(evidence='E/C 50 mm to axis, axis +1.2 cm', **edge):
    return dspy_steps.PieceSpacing(
        edge_spacing=dspy_steps.EdgeReading(measured_from='dimension_line', **edge), evidence=evidence
    )


def _piece(text):
    return dict(piece=dict(page_text=text, bbox=[0, 0, 1, 1], source_text=[dict(text=text, bbox=[0.1, 0.1, 0.9, 0.9])]))


def test_dspy_reader_keeps_the_offset_unit_and_accepts_a_negative_result_made_positive():
    pred = type('Pred', (), {})()
    pred.reading = _reading(printed_value=50, unit='mm', offset=1.2, offset_unit='cm')
    assert dspy_steps.spacing_reward(_piece('E/C 50 mm to axis, axis +1.2 cm'), pred) == 1.0
    edge = pred.reading.edge_spacing
    assert edge_to_centre(edge.printed_value, edge.unit, dspy_steps._edge_reference(edge))['value'] == 62
    pred.reading = _reading(printed_value=50, unit='mm', offset=1.2, offset_unit='in')  # 'in' is not printed
    assert dspy_steps.spacing_reward(_piece('E/C 50 mm to axis, axis +1.2 cm'), pred) == 0.0
    # A negative E/C is no longer rejected: it is made positive (70) and flagged for review.
    pred.reading = _reading('50 mm -120 mm', printed_value=50, unit='mm', offset=-120, offset_unit='mm')
    assert dspy_steps.spacing_reward(_piece('50 mm -120 mm'), pred) == 1.0
    edge = pred.reading.edge_spacing
    assert edge_to_centre(edge.printed_value, edge.unit, dspy_steps._edge_reference(edge))['value'] == 70


def test_export_fills_a_missing_length_unit_from_the_catalogue_note(tmp_path):
    from facade_dspy.core.storage import dump, read
    from facade_dspy.output.export import _apply_catalogue_unit

    dump(tmp_path / 'index' / 'p0002.json', dict(native_text='All dimensions in cm'))
    measurements = [
        dict(property='edge_spacing', value=5, unit=None),
        dict(property='spacing', value='d', unit=None),  # a symbol keeps no unit
        dict(property='depth', value=52, unit='mm'),
        dict(property='quantity', value=2, unit=None),
    ]
    _apply_catalogue_unit(tmp_path, measurements)
    assert [m['unit'] for m in measurements] == ['cm', None, 'mm', None]
    assert read(tmp_path / 'data/internal/catalogue_unit.json') == dict(unit='cm', pdf_page=2, filled_measurements=1)
    assert _edge_distance(dict(measurements[0], edge_reference=dict(measured_from='rail_end')))['value'] == 50


def _db_and_table(measurements):
    """article_db value and article table rows for the same facts, as export builds them."""
    linked = link_edge_offsets(measurements, {})
    db = [_edge_distance(m)['value'] for m in linked if m['property'] == 'edge_spacing']
    return db, {r['rail']: r for r in project(linked)['articles']}


EDGE_FROM_RAIL_END = dict(rail_end='x0', measured_from='rail_end', offset=None)


@pytest.mark.parametrize(
    'rail, offsets, others, db_value, table_x0',
    [
        ('top', [30], [], 80, [80, 80]),  # reaches article_db and the table
        ('top', [30, 40], [], None, None),  # two different offsets: both left unresolved
        ('all sides', [30], [('spacing', 300)], None, [80, 80]),  # per rail in the table only
    ],
    ids=['one-offset', 'two-offsets', 'all-rails-value'],
)
def test_an_offset_printed_on_its_own_is_linked_to_its_edge_value(rail, offsets, others, db_value, table_x0):
    edge = measurement('edge_spacing', 50, rail, edge_reference=EDGE_FROM_RAIL_END)
    top = [measurement(p, v, 'top') for p, v in others]
    top += [measurement('toggle offset', n, 'top', evidence=f'toggle offset {n}') for n in offsets]
    db, rows = _db_and_table([edge, *top])
    assert db == [db_value] and rows['top']['edge_spacing']['x0'] == table_x0
    if len(offsets) == 2:
        assert rows['top']['conflicts'] == ['edge_spacing_offset: 30 (p23) | 40 (p23)']


def test_linking_does_not_change_its_inputs():
    edge = measurement('edge_spacing', 50, 'top', edge_reference=dict(EDGE_FROM_RAIL_END))
    link_edge_offsets([edge, measurement('toggle offset', 30, 'top', evidence='toggle offset 30')], {})
    assert edge['edge_reference'] == EDGE_FROM_RAIL_END


def test_a_scanned_catalogue_unit_is_read_from_its_search_ocr(tmp_path):
    from facade_dspy.core.storage import dump, read
    from facade_dspy.output.export import _apply_catalogue_unit

    dump(tmp_path / 'index' / 'p0001.json', dict(native_text=''))
    dump(tmp_path / 'search_ocr_v1' / 'p0001.json', dict(text='NOTE: ALL DIMENSIONS IN INCH', method='rapidocr'))
    measurements = [dict(property='edge_spacing', value=2, unit=None)]
    _apply_catalogue_unit(tmp_path, measurements)
    assert measurements[0]['unit'] == 'inch'
    assert read(tmp_path / 'data/internal/catalogue_unit.json')['pdf_page'] == 1


def test_a_negative_result_made_positive_is_raised_for_review():
    from facade_dspy.output.export import _abs_corrected_edges

    corrected = dict(_edge_distance(_fact(5, 'mm', 'x0', -12, 'mm')), provenance={'pdf_page': 4})
    plain = _edge_distance(_fact(50, 'mm', 'x0', 12, 'mm'))
    [question] = _abs_corrected_edges([dict(profile_id='A1', edge_spacing=[corrected, plain])])
    assert question['category'] == 'edge_spacing_abs_corrected' and question['profile_id'] == 'A1'
    assert '-12' in question['message'] and '7' in question['message']
    assert question['provenance'] == {'pdf_page': 4}


def test_a_separate_offset_without_a_unit_takes_the_catalogue_unit_and_is_marked(tmp_path):
    from facade_dspy.core.storage import dump
    from facade_dspy.output.export import _apply_catalogue_unit

    dump(tmp_path / 'index' / 'p0001.json', dict(native_text='All dimensions in inch'))
    edge = measurement(
        'edge_spacing', 2, 'top', unit=None, edge_reference=dict(rail_end='x0', measured_from='rail_end', offset=None)
    )
    offset = measurement('toggle offset', 1, 'top', unit=None, evidence='toggle offset 1')
    printed = measurement('depth', 52, 'top', unit='mm')
    _apply_catalogue_unit(tmp_path, [edge, offset, printed])
    assert [(m['unit'], m.get('unit_source')) for m in (edge, offset, printed)] == [
        ('inch', 'catalogue'),
        ('inch', 'catalogue'),
        ('mm', None),
    ]
    db, rows = _db_and_table([edge, offset])
    assert db == [pytest.approx(76.2)] and rows['top']['edge_spacing']['x0'] == [pytest.approx(76.2)] * 2


def test_an_interval_with_a_negative_limit_stays_a_question_in_both_outputs():
    reference = dict(rail_end='x0', measured_from='dimension_line', offset=-25, offset_unit='mm')
    crossing = measurement('edge_spacing', [20, 30], 'top', bound='interval', edge_reference=reference)
    db, rows = _db_and_table([crossing])
    assert db == [None] and rows['top']['edge_spacing']['x0'] is None
    assert rows['top']['edge_spacing_rule']['x0'] == ['20 - 25', '30 - 25']
    positive = measurement('edge_spacing', [30, 40], 'top', bound='interval', edge_reference=reference)
    db, rows = _db_and_table([positive])
    assert db == [[5, 15]] and rows['top']['edge_spacing']['x0'] == [5, 15]


def test_a_negative_printed_edge_value_is_treated_the_same_in_dspy_and_article_db():
    pred = type('Pred', (), {})()
    pred.reading = dspy_steps.PieceSpacing(
        edge_spacing=dspy_steps.EdgeReading(printed_value=-50, unit='mm', measured_from='rail_end'), evidence='-50 mm'
    )
    assert dspy_steps.spacing_reward(_piece('-50 mm'), pred) == 1.0
    edge = pred.reading.edge_spacing
    dspy_value = edge_to_centre(edge.printed_value, edge.unit, dspy_steps._edge_reference(edge))
    db = _edge_distance(_fact(-50, 'mm', 'x0', None, None) | dict(edge_reference=dict(measured_from='rail_end')))
    assert dspy_value['value'] == db['value'] == 50 and dspy_value['abs_corrected']
    assert db['calculation_status'] == 'end_to_centre_abs'


def _limit(bound, value, rail='top', end='x0', condition=None, subject='entity:a', page=1):
    return dict(
        property='edge_spacing',
        value=value,
        unit='mm',
        bound=bound,
        rail=rail,
        condition=condition,
        datum=None,
        canonical_subject_id=subject,
        edge_reference=dict(rail_end=end, measured_from='rail_end'),
        provenance={'pdf_page': page},
        evidence=f'{bound} {value}',
    )


def test_a_minimum_and_a_maximum_for_the_same_place_are_one_range():
    from facade_dspy.catalogue.assembly import _merge_bounds

    [merged] = _merge_bounds([_limit('minimum', 100), _limit('maximum', 150)])
    assert (merged['value'], merged['bound']) == ([100, 150], 'interval')
    assert [ref['text'] for ref in merged['equivalent_evidence']] == ['minimum 100', 'maximum 150']


@pytest.mark.parametrize(
    'facts',
    [
        [_limit('minimum', 100, rail='top'), _limit('maximum', 150, rail='left')],  # another rail
        [_limit('minimum', 100, end='x0'), _limit('maximum', 150, end='x1')],  # another rail end
        [_limit('minimum', 100, condition='A'), _limit('maximum', 150, condition='B')],  # another condition
        [_limit('minimum', 100, page=1), _limit('maximum', 150, page=2)],  # another page
        [_limit('minimum', 200), _limit('maximum', 150)],  # minimum above maximum
        [_limit('minimum', 100), _limit('minimum', 90), _limit('maximum', 150)],  # two minimums
        [_limit('minimum', 100), _limit('maximum', 'd/2')],  # a symbolic limit stays a rule
    ],
)
def test_limits_of_different_places_or_unclear_pairs_are_not_merged(facts):
    from facade_dspy.catalogue.assembly import _merge_bounds

    assert sorted(map(id, _merge_bounds(facts))) == sorted(map(id, facts))


def test_a_conflict_between_rails_does_not_hide_the_value_a_row_computed_for_its_own_rail():
    from facade_dspy.output.article_table import _hide_conflicted_values

    article = dict(
        edge_spacing=dict(value=[100, 150], evidence=[]),
        depth=dict(value=50, evidence=[]),
        conflicts=['edge_spacing: 100 – 150 mm (p1) | min 100 mm (p1)', 'depth: 50 mm (p1) | 60 mm (p2)'],
    )
    row = dict(edge_spacing=dict(x0=[100, 150], x1=None), depth=50, conflicts=[])
    _hide_conflicted_values(row, article, own_fields={'edge_spacing'})
    assert row['edge_spacing'] == dict(x0=[100, 150], x1=None)  # computed from the row's own rail facts
    assert row['depth'] is None and row['conflicts'] == ['depth: 50 mm (p1) | 60 mm (p2)']  # not per rail
    row = dict(edge_spacing=dict(x0=[100, 150], x1=None), depth=50, conflicts=[])
    _hide_conflicted_values(row, article)  # a row without its own edge facts still takes the article's conflict
    assert row['edge_spacing'] is None


def test_opposite_offset_directions_at_the_two_ends_of_a_rail_are_a_question():
    from facade_dspy.output.article_table import offset_direction_questions

    def end(rail_end, offset, value=100):
        reference = dict(rail_end=rail_end, measured_from='dimension_line', offset=offset, offset_unit='mm')
        return measurement('edge_spacing', value, 'left', bound='minimum', edge_reference=reference)

    [question] = offset_direction_questions([end('x0', -30), end('x1', 30)])
    assert question['category'] == 'edge_spacing_offset_direction' and question['provenance'] == {'pdf_page': 23}
    assert list(offset_direction_questions([end('x0', 30), end('x1', 30)])) == []  # same direction
    assert list(offset_direction_questions([end('x0', -30), end('x1', 20)])) == []  # different sizes
    assert list(offset_direction_questions([end('x0', -30), end('x1', 30, value=120)])) == []  # other limits


def _direction_end(rail_end, offset, unit='mm', subject='entity:a', rail='left'):
    reference = dict(rail_end=rail_end, measured_from='dimension_line', offset=offset, offset_unit=unit)
    fact = measurement('edge_spacing', 100, rail, bound='minimum', edge_reference=reference)
    return dict(fact, canonical_subject_id=subject)


def test_offset_direction_questions_name_the_article_and_survive_deduplication():
    from facade_dspy.output.article_table import offset_direction_questions
    from facade_dspy.output.export import tidy_questions

    facts = [
        _direction_end(end, off, subject=s) for s in ('entity:a', 'entity:b') for end, off in (('x0', -30), ('x1', 30))
    ]
    questions = list(offset_direction_questions(facts, {'entity:a': 'A1', 'entity:b': 'B1'}))
    assert [q['profile_id'] for q in questions] == ['A1', 'B1']
    kept, _ = tidy_questions(questions)
    assert sorted(q['profile_id'] for q in kept if q['category'] == 'edge_spacing_offset_direction') == ['A1', 'B1']


def test_offset_directions_are_compared_in_mm_and_need_a_rail():
    from facade_dspy.output.article_table import offset_direction_questions

    assert list(offset_direction_questions([_direction_end('x0', -3, 'cm'), _direction_end('x1', 3, 'mm')])) == []
    assert len(list(offset_direction_questions([_direction_end('x0', -3, 'cm'), _direction_end('x1', 30, 'mm')]))) == 1
    no_rail = [_direction_end('x0', -30, rail=None), _direction_end('x1', 30, rail=None)]
    assert list(offset_direction_questions(no_rail)) == []


# test_dimension_geometry.py


def test_dimension_bar_rejoins_around_printed_value():
    strokes = [[(0.2, 0.29, 0.1), (0.32, 0.5, 0.1), (0.1, 0.2, 0.1)], []]
    assert list(dimension_bars([0.29, 0.09, 0.32, 0.11], strokes)) == [(0, 0.2, 0.5, 0.1)]


def test_profile_depth_rejects_glazing_cavity_with_matching_contour():
    contours = [[(0.3, 0.55, 0.5)], []]
    profile = dict(id='sash', detail_id='section', bbox=[0.3, 0.5, 0.55, 0.56])
    front_pane = dict(detail_id='section', bbox=[0.26, 0.38, 0.28, 0.7])
    rear_pane = dict(detail_id='section', bbox=[0.55, 0.38, 0.57, 0.7])

    assert list(profile_owners(0, 0.3, 0.55, 0.2, contours, [profile], [front_pane]))[0][0] == 'sash'
    assert not list(profile_owners(0, 0.3, 0.55, 0.2, contours, [profile], [front_pane, rear_pane]))
