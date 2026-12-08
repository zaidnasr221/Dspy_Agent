"""The engineer's rules on printed values found by the code review: ranges, source order, rail ends, depth from
an offset, lengths in mm, quantity rules, answers, letter case and the sheet score."""

from facade_dspy.catalogue import deliverables as D
from facade_dspy.catalogue.assembly import _edge
from facade_dspy.catalogue.catalogue_databases import _edge_distance
from facade_dspy.catalogue.lengths import comparison_key
from facade_dspy.evaluation.sheet_score import _given
from facade_dspy.output.article_table import _quantity as table_quantity, link_edge_offsets
from facade_dspy.output.placement_values import _quantity, placement
from facade_dspy.output.published import _fields, _summary, apply_answers, publish
from facade_dspy.output.questions import question
from facade_dspy.output.units import in_mm, section_size

def _ref(page, kind='table', text=None):
    return [dict(page=page, kind=kind, bbox=None, text=text)]

def _table(page, detail='t'):
    return dict(page=page, view_type='table', detail_id=detail, title='t')

def _row(page, **values):
    return dict(
        profile_id='G1',
        profile_role='gasket',
        label='G1',
        evidence_status='explicit',
        other={},
        sources=[],
        missing_information=[],
        conflicts=[],
        system=[],
        occurrence_id=f'o{page}{len(values)}',
        **values,
    )

def _sized(other, depth=None):
    return dict(other=other, depth=depth, conflicts=[], missing_information=[])

def test_a_printed_range_of_counts_is_one_count_min_max():
    assert _quantity([2.0, 4.0], 'interval', 'side') == ([2, 4], 'side')
    assert table_quantity(dict(value=[2.0, 4.0], property='quantity')) == [2, 4]
    # different counts of the placements are text, so a list is always one count's range
    assert (
        _summary([dict(quantity=2, quantity_basis=None), dict(quantity=[2, 4], quantity_basis=None)])['quantity']
        == '2 | 2-4'
    )

def test_a_printed_size_range_is_the_constraint():
    for text, expected in (('5-7', [5, 7]), ('6-7 mm', [6, 7]), ('5 – 7', [5, 7]), ('5 — 7', [5, 7])):
        article = _sized({'printed_size': dict(value=text, unit=None, evidence=_ref(62))})
        D._printed_constraint(article, [])
        assert article['constraint']['value'] == expected

def test_the_table_wins_over_the_drawing_with_a_question_and_one_page_sizes_stay_joined():
    article = _sized(
        {'gasket_size': dict(value='12 mm | 16 mm', unit=None, evidence=_ref(25))},
        depth=dict(value=9.0, unit='mm', evidence=_ref(30, 'detail', '9 mm')),
    )
    D._printed_constraint(article, [({}, _table(25)), ({}, dict(page=30, view_type='section'))])
    assert article['constraint']['value'] == '12 mm | 16 mm'
    assert [c['field'] for c in article['conflicts']] == ['constraint']
    one_page = _sized(
        {'size': dict(value=12.0, unit='mm', evidence=_ref(25, 'detail', '12 mm'))},
        depth=dict(value=9.0, unit='mm', evidence=_ref(25, 'detail', '9 mm')),
    )
    D._printed_constraint(one_page, [({}, _table(25)), ({}, dict(page=30, view_type='section'))])
    assert (one_page['constraint']['value'], one_page['conflicts']) == ('12 mm | 9 mm', [])

def _color(value, page):
    return dict(value=value, unit=None, evidence=_ref(page))

def test_the_same_level_on_two_pages_is_null_with_a_question_even_with_joined_values():
    rows = [
        (_row(25, color=_color('grey', 25)), _table(25, 'a')),
        (_row(25, color=_color('black', 25)), _table(25, 'b')),
        (_row(58, color=_color('white', 58)), _table(58, 'c')),
    ]
    record = D._merge(rows)
    assert record['color'] is None
    assert {c['value'] for c in record['conflicts'][0]['claims']} == {'grey', 'black', 'white'}

def test_values_of_one_page_read_in_details_on_other_pages_are_joined_without_a_question():
    # a table printed on p22 read again in a detail of p25: by its evidence, one page
    rows = [
        (_row(25, color=_color('grey', 22)), _table(25, 'a')),
        (_row(22, color=_color('black', 22)), _table(22, 'b')),
    ]
    record = D._merge(rows)
    assert set(record['color']['value'].split(' | ')) == {'grey', 'black'} and record['conflicts'] == []

def _edge_row(value, end, page):
    edge = dict(
        value=value,
        unit='mm',
        rail='top',
        condition=None,
        datum=None,
        edge_reference=dict(rail_end=end, measured_from='rail_end', offset=None),
        evidence=_ref(page, 'detail'),
    )
    return _row(page, edge_spacing=edge), dict(page=page, view_type='section', detail_id=f'd{page}', title='t')

def test_the_other_rail_end_is_another_place_not_a_conflict():
    record = D._merge([_edge_row(100.0, 'x0', 22), _edge_row(150.0, 'x1', 23)])
    assert record['conflicts'] == [] and record['places']['edge_spacing'][0]['value'] == 150.0

def _depth(edge):
    article = dict(depth=None, missing_information=['depth'], conflicts=[])
    D._offset_depth(article, [(dict(edge_spacing=dict(edge, evidence=[])), dict(page=23, view_type='section'))])
    return article['depth'] and article['depth']['value']

def test_an_offset_not_printed_gives_no_depth_and_one_printed_in_cm_is_converted():
    reference = dict(rail_end='x0', measured_from='dimension_line', offset=None, offset_unit=None)
    fact = dict(
        property='edge_spacing',
        value=130.0,
        unit='mm',
        rail='top',
        canonical_subject_id='n1',
        evidence='130',
        provenance=dict(pdf_page=23),
        edge_reference=reference,
    )
    [linked] = link_edge_offsets([fact], {'n1': 'c1'})
    assert linked['edge_reference']['offset'] is None
    assert _depth(_edge(dict(_edge_distance(linked), page=23))) is None
    in_cm = dict(fact, value=15.0, unit='cm', edge_reference=dict(reference, offset=3.0))
    assert _depth(_edge(dict(_edge_distance(in_cm), page=23))) == 60.0  # 2 x 3 cm

def test_every_length_field_is_published_in_mm():
    assert in_mm('width', dict(value='5', unit=None), 'cm') == dict(value=50.0, unit='mm')
    assert in_mm('gasket_size', dict(value=0.5, unit='cm'), 'mm') == dict(value=5.0, unit='mm')
    assert in_mm('weight', dict(value=1.2, unit='kg/m'), 'cm') == dict(value=1.2, unit='kg/m')
    assert section_size('20 X 16 mm') == dict(width=20, height=16)

def test_a_printed_quantity_rule_is_not_a_count_and_not_asked_for():
    article = dict(
        quantity=dict(value='As per grids', unit=None, evidence=[]),
        other={},
        missing_information=['depth'],
    )
    D._quantity_text(article)
    assert article['quantity'] is None and article['other']['quantity_rule']['value'] == 'As per grids'
    assert article['missing_information'] == ['depth']
    row = dict(rail='top', condition=None, quantity=None, quantity_rule='As per grids', edge_spacing=None)
    assert placement(row) is None  # a rule only: no placement value

def _published():
    article = dict(
        profile_id='A1',
        profile_role='gasket',
        printed_role=None,
        depth=None,
        constraint=None,
        material=None,
        finish=None,
        color=None,
        other={},
        occurrences=[dict(page=4)],
        conflicts=[],
        missing_information=[],
    )
    row = dict(
        profile_id='A1',
        rail='Top',
        condition=None,
        edge_spacing=dict(x0=[100.0, 100.0], x1=[100.0, 100.0]),
        spacing=300.0,
        quantity=None,
        pages=[4],
    )
    db = dict(catalogue='C', articles=[article])
    return publish(db, dict(catalogue='C', assemblies=[]), dict(articles=[row]))[0]

def test_an_answer_sets_a_value_left_out_and_the_summary_follows_the_placements():
    asked = question('conflict', 'A1: infill: 6 mm (p3) | 8 mm (p8)', {}, about=('A1', ['infill']))
    answers = [
        dict(profile_id='A1', field='infill', value='8 mm'),  # left out for its conflict
        dict(profile_id='A1', field='spacing', value=400, rail='top'),  # the rail as published: lowercase
    ]
    published, left = apply_answers(_published(), [asked], answers)
    article = published['articles'][0]
    assert article['other']['infill'] == '8 mm' and left == []
    assert (article['placements'][0]['spacing'], article['spacing']) == (400, 400)

def test_letter_case_never_makes_two_values():
    assert comparison_key('color', 'Black') == comparison_key('color', 'black ')
    assert (
        D._merge(
            [(_row(25, color=_color('Black', 25)), _table(25)), (_row(58, color=_color('black', 58)), _table(58))]
        )['conflicts']
        == []
    )

def test_the_sheet_score_reads_every_published_shape():
    article = dict(
        edge_spacing=[{'x0': [100, 150], 'x1': [100, 100]}, {'x0': [50, 50], 'x1': None}],
        spacing='300 mm | max 200 mm',
        quantity=[2, 4],
        placements=[],
    )
    assert _given(article, 'edge_spacing') == ['100-150', 100, 50]
    assert _given(article, 'spacing') == ['300 mm', 'max 200 mm']
    assert _given(article, 'quantity') == ['2-4']

def test_the_not_printed_question_names_fields_only():
    assert _fields(['depth', 'variant not identified: A 1, A 2', 'spacing rail or unit unresolved']) == ['depth']

def test_the_size_beside_the_shape_is_the_constraint_and_the_name_size_only_without_it():
    beside = dict(value=[7.0, 9.0], unit=None, evidence=_ref(49, 'detail', '7-9'))
    in_name = dict(value=8.0, unit='mm', evidence=_ref(49, 'detail', 'Inner glazing gasket (8mm)'))
    article = _sized({'shape_range': beside}, depth=in_name)  # the reader names the shape size its own way
    D._printed_constraint(article, [({}, _table(49))])
    assert (article['constraint']['value'], article['depth'], article['conflicts']) == ([7, 9], None, [])
    named_only = _sized({'gasket_size': dict(in_name)})
    D._printed_constraint(named_only, [({}, _table(49))])
    assert named_only['constraint']['value'] == 8
    assert D.is_size_property('section_size') and not D.is_size_property('nominal_gasket_width')
