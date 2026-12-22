"""The engineer's rules on printed values found by the code review: ranges, source order, rail ends, depth from
an offset, lengths in mm, quantity rules, answers, letter case and the sheet score."""

from cwc_catalogue.postprocess import deliverables as D
from cwc_catalogue.postprocess.articles import field_name
from cwc_catalogue.postprocess.assembly import _edge
from cwc_catalogue.postprocess.catalogue_databases import _edge_distance
from cwc_catalogue.postprocess.lengths import comparison_key
from cwc_catalogue.postprocess.names import BESIDE_SHAPE, IN_NAME, SIZES
from cwc_catalogue.evaluation.sheet_score import _given
from cwc_catalogue.output.article_table import _quantity as table_quantity, link_edge_offsets
from cwc_catalogue.output.placement_values import _quantity, placement
from cwc_catalogue.output.published import _fields, _summary, apply_answers, publish
from cwc_catalogue.output.questions import question
from cwc_catalogue.output.units import in_mm, section_size
from helpers.rows import article_row, ref as _ref, sized as _sized

def _row(page, other=None, **values):
    return article_row(f'o{page}{len(values)}', other=other, **values)

def _table(page, detail='t'):
    return dict(page=page, view_type='table', detail_id=detail, title='t')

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
        D._printed_constraint(article, [({}, _table(62))])
        assert article['constraint']['value'] == expected

def test_the_table_wins_over_the_drawing_and_one_page_sizes_stay_joined():
    article = _sized(
        {'gasket_size': dict(value='12 mm | 16 mm', unit=None, evidence=_ref(25))},
        depth=dict(value=9.0, unit='mm', evidence=_ref(30, 'detail', '9 mm')),
    )
    D._printed_constraint(article, [({}, _table(25)), ({}, dict(page=30, view_type='section'))])
    assert article['constraint']['value'] == '12 mm | 16 mm'  # the drawing's 9 is no source of it
    assert article['conflicts'] == []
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
    return publish(db, dict(catalogue='C', assemblies=[]), dict(articles=[dict(row, placement=placement(row))]))[0]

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
    beside = dict(value=[7.0, 9.0], unit=None, evidence=_ref(49, 'table', 'Gasket size'))  # a header is no name
    in_name = dict(value=8.0, unit='mm', evidence=_ref(49, 'detail', 'Inner glazing gasket (8mm)'))
    article = _sized({'printed_size': beside, 'gasket_size': dict(in_name)}, depth=in_name)
    D._printed_constraint(article, [({}, _table(49))])
    assert (article['constraint']['value'], article['depth'], article['conflicts']) == ([7, 9], None, [])
    named_only = _sized({'gasket_size': dict(in_name)})
    D._printed_constraint(named_only, [({}, _table(49))])
    assert named_only['constraint']['value'] == 8  # no other size printed: the name's
    # older readings name the size beside the shape their own way; a section number is no size
    assert {field_name(n) for n in ('shape', 'shape range', 'section_size', 'size_range')} <= set(BESIDE_SHAPE)
    assert field_name('Section No.') not in SIZES

def test_the_table_wins_and_a_profile_sheet_size_inside_its_range_agrees():
    table = dict(value=[6.0, 7.0], unit='mm', evidence=_ref(22))
    profile = dict(value=6.0, unit='mm', evidence=_ref(58, 'detail'))
    rows = [({}, _table(22)), ({}, dict(page=58, view_type='profile_2d'))]
    inside = _sized({'printed_size': table, 'size': profile})
    D._printed_constraint(inside, rows)
    assert (inside['constraint']['value'], inside['conflicts']) == ([6, 7], [])
    outside = _sized({'printed_size': table, 'size': dict(profile, value=9.0)})
    D._printed_constraint(outside, rows)
    assert outside['constraint']['value'] == [6, 7]
    assert outside['conflicts'][0]['claims'] == [
        {'value': '6 – 7 mm', 'pages': [22]},
        {'value': '9 mm', 'pages': [58]},
    ]

def test_the_name_size_beside_a_printed_size_is_no_question():
    beside = dict(value=[7.0, 9.0], unit='mm', evidence=_ref(49, 'table', 'Gasket size'))
    inside = _sized({'printed_size': beside, 'size_in_name': dict(value=8.0, unit='mm', evidence=_ref(49))})
    D._printed_constraint(inside, [({}, _table(49))])
    assert (inside['constraint']['value'], inside['conflicts']) == ([7, 9], [])
    outside = _sized({'printed_size': beside, 'size_in_name': dict(value=12.0, unit='mm', evidence=_ref(49))})
    D._printed_constraint(outside, [({}, _table(49))])
    # the size beside the shape is kept; the name's size stays in other, never asked about (engineer 2026-12-16)
    assert (outside['constraint']['value'], outside['conflicts']) == ([7, 9], [])
    assert outside['other']['size_in_name']['value'] == 12
    only = _sized({'size_in_name': dict(value=8.0, unit='mm', evidence=_ref(49))})
    D._printed_constraint(only, [({}, _table(49))])
    assert only['constraint']['value'] == 8  # no size beside the shape: the name's size

def test_a_size_the_part_is_made_for_is_read_like_a_size_in_its_name():
    made_for = dict(value='12 x 6', unit='mm', condition='spacer', evidence=_ref(76))
    only = _sized({'size_for': dict(made_for)})
    D._printed_constraint(only, [({}, _table(76))])
    assert only['constraint']['value'] == '12 x 6 mm' and only['conflicts'] == []
    beside = dict(value=20.0, unit='mm', evidence=_ref(76, 'table', 'Size'))
    both = _sized({'printed_size': beside, 'size_for': dict(made_for)})
    D._printed_constraint(both, [({}, _table(76))])
    # the size beside the shape comes first; the size it is made for stays in other, never asked about
    assert (both['constraint']['value'], both['conflicts']) == (20, [])
    assert both['other']['size_for']['value'] == '12 x 6'
    assert 'size_for' in SIZES and 'size_for' in IN_NAME

def test_sizes_that_agree_give_the_range_and_one_size_alone_stays_one_size():
    rows = [({}, _table(22)), ({}, dict(page=58, view_type='profile_2d'))]
    table = dict(value=8.0, unit='mm', evidence=_ref(22))
    sheet = dict(value=[7.0, 9.0], unit='mm', evidence=_ref(58, 'detail'))
    both = _sized({'printed_size': table, 'size': sheet})
    D._printed_constraint(both, rows)  # the table's 8 lies in the profile sheet's 7-9: the range
    assert (both['constraint']['value'], both['constraint']['bound'], both['conflicts']) == ([7, 9], 'interval', [])
    assert {e['page'] for e in both['constraint']['evidence']} == {22, 58}
    alone = _sized({'printed_size': dict(table)})
    D._printed_constraint(alone, rows)
    assert (alone['constraint']['value'], alone['constraint']['bound']) == (8, 'exact')
    same = _sized({'printed_size': dict(table), 'size': dict(sheet, value=8.0)})
    D._printed_constraint(same, rows)
    assert same['constraint']['value'] == 8
    named = _sized({'printed_size': dict(table), 'size_in_name': dict(value=[7.0, 9.0], unit='mm', evidence=_ref(22))})
    D._printed_constraint(named, rows)  # the name's range gives nothing: the size beside the shape alone
    assert named['constraint']['value'] == 8 and named['conflicts'] == []

def test_through_merge_a_table_size_inside_a_profile_sheet_range_gives_the_range():
    profile = dict(page=58, view_type='profile_2d', detail_id='p', title='t')
    drawing = dict(page=30, view_type='assembly_section_2d', detail_id='d', title='t')
    rows = [
        (_row(22, other={'gasket_size': _cell('Gasket size', '8 mm', 22)}), _table(22)),
        (_row(58, other={'gasket_size': dict(value=[7.0, 9.0], unit='mm', evidence=_ref(58, 'detail'))}), profile),
        (_row(30, other={'gasket_size': dict(value=[6.0, 10.0], unit='mm', evidence=_ref(30, 'detail'))}), drawing),
    ]
    article = D._merge(rows)
    D._printed_constraint(article, rows)  # a drawing's range never gives it
    assert article['constraint']['value'] == [7, 9] and article['conflicts'] == []

def test_a_count_range_printed_as_text_is_the_count_and_a_rule_anywhere_is_the_quantity_rule():
    article = dict(
        quantity=dict(value='2 – 4 per side', evidence=[]),
        other={'quantity': dict(value='as per grids', evidence=[])},
        missing_information=['quantity'],
        places={'quantity': [dict(value='As per grids', condition='at corners', evidence=[])]},
    )
    D._quantity_text(article)
    assert (article['quantity']['value'], article['quantity']['per']) == ([2, 4], 'side')
    assert article['other']['quantity_rule']['value'].casefold() == 'as per grids'  # once, whatever its case
    assert article['places'] == {'quantity': []} and article['missing_information'] == []
    assert table_quantity(dict(value='2-4')) == [2, 4]

def test_a_placement_answer_keeps_an_earlier_answer_for_another_field():
    answers = [
        dict(profile_id='A1', field='spacing', value=500),
        dict(profile_id='A1', field='quantity', value=2, rail='top'),
    ]
    article = apply_answers(_published(), [], answers)[0]['articles'][0]
    assert (article['spacing'], article['quantity']) == (500, 2)

def test_the_questions_the_answers_add_are_listed_once_in_order():
    from cwc_catalogue.output.questions import tidy

    bad = [dict(profile_id='A1', field='nothing', value=1)] * 2
    _, left = apply_answers(_published(), [question('conflict', 'A1: x', dict(pdf_page=9))], bad)
    tidied = tidy(left)
    assert [q['category'] for q in tidied] == ['conflict', 'invalid_answer']  # by page; the same answer once

def test_one_table_printed_again_on_another_page_is_no_conflict():
    rows = [
        (_row(22, color=_color('grey', 22)), _table(22, 'a')),
        (_row(22, color=_color('black', 22)), _table(22, 'b')),
        (_row(25, color=_color('Black', 25)), _table(25, 'c')),
        (_row(25, color=_color('grey', 25)), _table(25, 'd')),
    ]
    record = D._merge(rows)
    assert set(record['color']['value'].split(' | ')) == {'grey', 'black'} and record['conflicts'] == []

def test_joined_texts_hold_each_value_once_whatever_its_case():
    placements = [dict(spacing='Max d', quantity=None), dict(spacing='max d', quantity=None)]
    assert _summary(placements)['spacing'] == 'Max d'

def test_a_lower_source_on_the_same_page_is_a_question_and_the_table_value_is_kept():
    drawing = dict(page=22, view_type='assembly_section_2d', detail_id='d', title='t')
    record = D._merge(
        [
            (_row(22, color=_color('black', 22)), _table(22)),
            (_row(22, color=dict(_color('grey', 22), evidence=_ref(22, 'detail'))), drawing),
        ]
    )
    assert record['color']['value'] == 'black' and [c['field'] for c in record['conflicts']] == ['color']

def test_a_value_with_no_rail_end_is_compared_with_each_end_and_other_places_with_each_other():
    no_end, (row, output) = _edge_row(100.0, None, 22), _edge_row(150.0, 'x0', 23)
    record = D._merge([no_end, (row, output)])  # x0 prints 150, the value for both ends 100: x0 has none
    assert record['places'] == {} and [c['field'] for c in record['conflicts']] == ['edge_spacing']

    def left(value, page):
        row, output = _edge_row(value, 'x0', page)
        return dict(row, edge_spacing=dict(row['edge_spacing'], rail='left')), output

    record = D._merge([_edge_row(80.0, 'x0', 21), left(100.0, 22), left(150.0, 23)])
    assert record['edge_spacing']['value'] == 80.0 and record['places'] == {}
    assert [c['field'] for c in record['conflicts']] == ['edge_spacing']

def test_different_counts_are_written_with_what_each_is_per():
    placements = [dict(quantity=2, quantity_basis='side'), dict(quantity=[2, 4], quantity_basis='transom')]
    assert _summary(placements)['quantity'] == '2 per side | 2-4 per transom'

def _cell(header, value, page):
    """A table cell as _merge reads it: named by its column header, its evidence text the header."""
    return dict(value=value, unit=None, evidence=_ref(page, 'table', header))

def test_counts_of_one_table_page_are_kept_as_printed_and_a_rule_never_competes_with_a_count():
    rows = [
        (_row(22, quantity=dict(value='2 per side', evidence=_ref(22))), _table(22, 'a')),
        (_row(22, quantity=dict(value='4 per transom', evidence=_ref(22))), _table(22, 'b')),
        (_row(30, quantity=dict(value='As per grids', evidence=_ref(30))), _table(30, 'c')),
    ]
    article = D._merge(rows)
    article['other'] = {}
    D._quantity_text(article)
    assert article['quantity']['value'] == '2 per side | 4 per transom'
    assert article['other']['quantity_rule']['value'] == 'As per grids'

def test_a_lower_source_on_another_page_keeps_the_rows_of_one_table_joined():
    drawing = dict(page=30, view_type='assembly_section_2d', detail_id='d', title='t')
    rows = [
        (_row(22, color=_color('grey', 22)), _table(22, 'a')),
        (_row(22, color=_color('black', 22)), _table(22, 'b')),
        (_row(30, color=dict(_color('white', 30), evidence=_ref(30, 'detail'))), drawing),
    ]
    record = D._merge(rows)
    assert record['color']['value'] == 'grey | black'
    assert {c['value'] for c in record['conflicts'][0]['claims']} == {'grey', 'black', 'white'}

def test_a_repeated_table_with_an_agreeing_drawing_is_joined_with_no_question():
    drawing = dict(page=30, view_type='assembly_section_2d', detail_id='d', title='t')
    rows = [
        (_row(22, color=_color('grey', 22)), _table(22, 'a')),
        (_row(22, color=_color('black', 22)), _table(22, 'b')),
        (_row(25, color=_color('grey', 25)), _table(25, 'c')),
        (_row(25, color=_color('black', 25)), _table(25, 'd')),
        (_row(30, color=dict(_color('grey', 30), evidence=_ref(30, 'detail'))), drawing),
    ]
    record = D._merge(rows)
    assert record['color']['value'] == 'grey | black' and record['conflicts'] == []

def test_through_merge_a_profile_size_inside_the_table_range_and_a_drawing_size_ask_nothing():
    profile = dict(page=58, view_type='profile_2d', detail_id='p', title='t')
    drawing = dict(page=30, view_type='assembly_section_2d', detail_id='d', title='t')
    rows = [
        (_row(22, other={'gasket_size': _cell('Gasket size', '7-9 mm', 22)}), _table(22)),
        (_row(58, other={'gasket_size': dict(value=8.0, unit='mm', evidence=_ref(58, 'detail', '8 mm'))}), profile),
        (_row(30, other={'gasket_size': dict(value=12.0, unit='mm', evidence=_ref(30, 'detail', '12 mm'))}), drawing),
    ]
    article = D._merge(rows)
    D._printed_constraint(article, rows)
    assert article['constraint']['value'] == [7, 9] and article['conflicts'] == []

def test_an_older_reading_keeps_the_shape_size_over_the_name_size_within_one_source():
    rows = [
        (
            _row(
                49,
                depth=dict(value=8.0, unit='mm', evidence=_ref(49, 'detail', 'Inner glazing gasket (8mm)')),
                other={'gasket_size': _cell('Gasket size', '7-9', 49)},
            ),
            _table(49),
        )
    ]
    article = D._merge(rows)
    D._printed_constraint(article, rows)
    assert article['constraint']['value'] == [7, 9]

def test_an_answered_count_keeps_what_each_count_is_per():
    published = _published()
    article = published['articles'][0]
    article['placements'] = [
        dict(article['placements'][0], rail='top', quantity=2),
        dict(article['placements'][0], rail='left', quantity=4),
    ]
    article.update(quantity='2 per side | 4 per transom')
    answered = apply_answers(published, [], [dict(profile_id='A1', field='quantity', value=3, rail='left')])[0]
    assert answered['articles'][0]['quantity'] == '2 per side | 3 per transom'

def _drawn(page, detail='d'):
    return dict(page=page, view_type='assembly_section_2d', detail_id=f'{detail}{page}', title='t')

def test_a_detail_conflict_at_another_place_stays_a_question_and_keeps_the_place():
    row, _ = _edge_row(100.0, 'x0', 22)
    row['conflicts'] = [
        dict(field='edge_spacing', claims=[{'value': '100 mm', 'pages': [22]}, {'value': '150 mm', 'pages': [22]}])
    ]
    table_row, _ = _edge_row(120.0, 'x0', 40)
    record = D._merge([(table_row, _table(40)), (row, _drawn(22))])
    assert record['places'] == {}  # no value without its rail
    assert {c['value'] for c in record['conflicts'][0]['claims']} == {'100 mm', '120 mm', '150 mm'}

def test_a_drawing_value_on_a_table_page_is_a_drawing_value():
    drawing = _row(22, color=dict(_color('grey', 22), evidence=_ref(22, 'detail')))
    drawing['conflicts'] = [
        dict(field='color', claims=[{'value': 'grey', 'pages': [22]}, {'value': 'white', 'pages': [22]}])
    ]
    record = D._merge([(_row(22, color=_color('grey', 22)), _table(22)), (drawing, _drawn(22))])
    assert record['color']['value'] == 'grey' and [c['field'] for c in record['conflicts']] == ['color']

def test_a_stated_depth_keeps_its_question_and_drawing_only_sizes_ask_nothing():
    stated = dict(value=50.0, unit='mm', evidence=_ref(22, 'table', 'Depth'))
    article = _sized({}, depth=stated)
    article['conflicts'] = [
        dict(field='depth', claims=[{'value': '50 mm', 'pages': [22]}, {'value': '60 mm', 'pages': [58]}])
    ]
    D._printed_constraint(article, [({}, _table(22)), ({}, dict(page=58, view_type='profile_2d'))])
    assert article['depth']['value'] == 50 and [c['field'] for c in article['conflicts']] == ['depth']
    drawn = _sized({})
    drawn['conflicts'] = [
        dict(field='gasket_size', claims=[{'value': '9 mm', 'pages': [30]}, {'value': '10 mm', 'pages': [31]}])
    ]
    D._printed_constraint(drawn, [({}, _drawn(30)), ({}, _drawn(31))])
    assert drawn['conflicts'] == [] and 'constraint' not in drawn

def test_an_approximate_count_is_a_count_and_a_rule_in_joined_counts_is_set_apart():
    article = dict(quantity=dict(value='approx 2 | 4', evidence=[]), other={}, missing_information=[])
    D._quantity_text(article)
    assert article['quantity']['value'] == 'approx 2 | 4' and 'quantity_rule' not in article['other']
    mixed = dict(quantity=dict(value='2 | as per grids', evidence=[]), other={}, missing_information=[])
    D._quantity_text(mixed)
    assert mixed['quantity']['value'] == 2 and mixed['other']['quantity_rule']['value'] == 'as per grids'

def test_a_value_for_both_ends_that_differs_at_one_end_holds_for_the_other_end():
    record = D._merge([_edge_row(150.0, 'x1', 21), _edge_row(100.0, None, 23)])  # one level, two pages
    assert record['edge_spacing'] is None  # x1: 150 and 100 from one level, none
    [x0] = record['places']['edge_spacing']
    assert (x0['value'], x0['edge_reference']['rail_end']) == (100.0, 'x0')
    assert [c['field'] for c in record['conflicts']] == ['edge_spacing']
    table = dict(_table(22), detail_id='t22')
    row, _ = _edge_row(100.0, None, 22)
    record = D._merge([(row, table), _edge_row(150.0, 'x0', 30)])  # a drawing at one end: the table's 100 holds
    assert record['edge_spacing']['value'] == 100.0 and [c['field'] for c in record['conflicts']] == ['edge_spacing']

def test_an_answer_on_a_count_printed_per_two_bases_asks_which():
    published = _published()
    article = published['articles'][0]
    article['placements'] = [
        dict(article['placements'][0], rail='top', quantity=2),
        dict(article['placements'][0], rail='left', quantity=2),
    ]
    article.update(quantity='2 per side | 2 per transom')
    _, left = apply_answers(published, [], [dict(profile_id='A1', field='quantity', value=3, rail='top')])
    assert [q['category'] for q in left] == ['conflict'] and 'per' in left[0]['message']

def test_sizes_joined_keep_their_printed_limit():
    rows = [({}, _table(22))]
    article = _sized({'size': dict(value='min 5 mm | 8 mm', unit=None, evidence=_ref(22))})
    article['other']['size'] = dict(value=5.0, unit='mm', bound='minimum', evidence=_ref(22))
    article['other']['gasket_size'] = dict(value=8.0, unit='mm', evidence=_ref(22))
    D._printed_constraint(article, rows)
    assert article['constraint']['value'] == 'min 5 mm | 8 mm'

def test_a_cell_of_dashes_only_prints_nothing():
    from cwc_catalogue.postprocess.scope import is_blank

    for value in ('', '-', '----', '—', '- / -', '( )', 'N/A'):
        assert is_blank(value), value
    for value in ('0', 'x', '\u25cf', '-5', 'a / b'):
        assert not is_blank(value), value

def test_a_range_printed_high_to_low_is_published_low_to_high():
    from cwc_catalogue.output.placement_values import _value
    from cwc_catalogue.output.published import _infill_values

    assert _value(dict(value='15-12 mm')) == [12, 15] and _value(dict(value=[15, 12], unit='mm')) == [12, 15]
    assert _infill_values([dict(value=[28, 24], unit='mm')], 'mm') == [[24, 28]]

def test_a_greater_or_less_sign_is_a_printed_limit():
    from cwc_catalogue.knowledge.numbers import parse_length

    assert parse_length('> 50 mm') == (50, 'minimum') and parse_length('<300 mm') == (300, 'maximum')
    assert parse_length('>= 50 mm') == (50, 'minimum') and parse_length('<= 300 mm') == (300, 'maximum')
