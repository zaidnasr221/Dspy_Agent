"""Every size printed for an article is its constraint (engineering decision): a gasket's "5 mm", a range
"6-7 mm", a size read as its depth. depth is only 2 x |edge offset| (_offset_depth)."""

from cwc_catalogue.postprocess.deliverables import _printed_constraint as _build
from helpers.conflicts import conflict, texts

def _size(value, page, unit='mm', bound='exact'):
    return dict(value=value, unit=unit, bound=bound, evidence=[dict(page=page, kind='detail', bbox=None, text=None)])

def _printed_constraint(article, rows=None):
    """The constraint; with no rows given, every page printing a size is a table page (a table gives it)."""
    if rows is None:
        facts = [article.get('depth'), *article['other'].values()]
        pages = {e.get('page') for fact in facts if fact for e in fact.get('evidence') or []}
        rows = [({}, dict(page=page, view_type='table')) for page in pages if page is not None]
    _build(article, rows)

def _article(**other):
    return dict(depth=None, other=other, conflicts=[], missing_information=['depth'])

def test_a_printed_size_is_its_constraint_not_its_depth():
    article = _article(size=_size(5, 22), nominal_size=_size(5, 58))
    _printed_constraint(article)
    assert article['depth'] is None
    assert (article['constraint']['value'], article['constraint']['bound']) == (5, 'exact')
    assert [e['page'] for e in article['constraint']['evidence']] == [22, 58]
    assert article['missing_information'] == ['depth']  # depth comes only from an edge offset

def test_a_printed_range_is_a_min_max_constraint_for_any_article():
    gasket = _article(size=_size([6, 7], 22, bound='interval'))
    _printed_constraint(gasket)
    assert (gasket['constraint']['value'], gasket['constraint']['bound']) == ([6, 7], 'interval')
    piece = _article(size=_size([20, 25], 3, bound='interval'))
    _printed_constraint(piece)
    assert piece['constraint']['value'] == [20, 25] and piece['missing_information'] == ['depth']

def test_a_single_size_of_any_article_is_its_constraint():
    profile = _article(size=_size(50, 1))
    _printed_constraint(profile)
    assert profile['constraint']['value'] == 50

def test_sizes_are_compared_in_mm_and_different_sizes_are_a_conflict():
    same = _article(size=_size(5, 1), nominal_size=_size(0.5, 2, unit='cm'))
    _printed_constraint(same)
    assert same['constraint']['value'] == 5
    different = _article(size=_size([6, 7], 22, bound='interval'), nominal_size=_size(6, 58))
    _printed_constraint(different)
    assert 'constraint' not in different  # two sizes from the same source level: none, with the conflict
    assert texts(different['conflicts']) == ['constraint: 6 – 7 mm (p22) | 6 mm (p58)']

def test_words_are_not_a_constraint():
    article = _article(size=dict(value='Shadow box perimeter', unit=None, evidence=[]))
    _printed_constraint(article)
    assert 'constraint' not in article and texts(article['conflicts']) == []

def test_a_depth_read_as_a_number_or_a_range_becomes_the_constraint():
    gasket = _article(size=_size(5, 58))
    gasket['depth'] = _size(5, 22)
    _printed_constraint(gasket)
    assert gasket['depth'] is None and gasket['constraint']['value'] == 5
    assert [e['page'] for e in gasket['constraint']['evidence']] == [58, 22]
    piece = _article()
    piece['depth'] = _size([20, 25], 3, bound='interval')
    _printed_constraint(piece)
    assert piece['depth'] is None and piece['constraint']['value'] == [20, 25]
    profile = _article()
    profile['depth'] = _size(50, 1)
    _printed_constraint(profile)
    assert profile['depth'] is None and profile['constraint']['value'] == 50  # never a printed depth

def test_constraint_evidence_has_no_repeats():
    page = dict(page=22, kind='detail', bbox=None, text='G1 5 mm')
    article = _article(size=dict(value=5, unit='mm', bound='exact', evidence=[page, page, page]))
    _printed_constraint(article)
    assert article['constraint']['evidence'] == [page]

def test_a_printed_range_is_a_number_not_a_symbolic_depth():
    from cwc_catalogue.postprocess.deliverables import nonnumeric_depth

    assert not nonnumeric_depth(dict(value=[6.0, 7.0], unit='mm', bound='interval'))
    assert nonnumeric_depth(dict(value='d/2', unit=None))
    assert not nonnumeric_depth(dict(value=50.0, unit='mm'))

def test_a_range_read_as_depth_and_another_printed_size_are_a_conflict():
    gasket = _article(nominal_size=_size(6, 58))
    gasket['depth'] = _size([6, 7], 22, bound='interval')
    _printed_constraint(gasket)
    assert 'constraint' not in gasket and gasket['depth'] is None
    assert texts(gasket['conflicts']) == ['constraint: 6 – 7 mm (p22) | 6 mm (p58)']

def test_an_assembly_drawing_gives_the_constraint_only_when_nothing_else_prints_one():
    article = _article(size=_size(5, 22), nominal_size=_size(6, 30))
    pages = [({}, dict(page=30, view_type='table')), ({}, dict(page=22, view_type='assembly_section_2d'))]
    _printed_constraint(article, pages)  # the table's size wins, with no question about the drawing's (engineer)
    assert article['constraint']['value'] == 6 and texts(article['conflicts']) == []
    drawing_only = _article(size=_size(14.5, 22))
    _printed_constraint(drawing_only, pages)  # engineer 2026-12-13: the drawing's size is the constraint
    assert drawing_only['constraint']['value'] == 14.5
    bare_depth = _article()
    bare_depth['depth'] = _size(9, 22)
    _printed_constraint(bare_depth, pages)
    assert bare_depth['constraint']['value'] == 9 and bare_depth['depth'] is None

def test_a_depth_conflict_becomes_a_constraint_conflict_and_the_first_source_is_kept():
    gasket = _article()
    gasket['depth'] = _size(5, 42)
    gasket['conflicts'] = [conflict('depth: 5 mm (p42) | 6 mm (p43)'), conflict('color: black (p42) | grey (p43)')]
    pages = [({}, dict(page=42, view_type='table')), ({}, dict(page=43, view_type='profile_2d'))]
    _printed_constraint(gasket, pages)  # the table's 5 is kept; the profile sheet's 6 is a question
    assert gasket['depth'] is None and gasket['constraint']['value'] == 5
    assert texts(gasket['conflicts']) == ['constraint: 5 mm (p42) | 6 mm (p43)', 'color: black (p42) | grey (p43)']
    drawing = dict(_article(), depth=_size(5, 42), conflicts=[conflict('depth: 5 mm (p42) | 6 mm (p43)')])
    _printed_constraint(drawing, pages[:1])  # an assembly drawing's size is no question (engineer)
    assert drawing['constraint']['value'] == 5 and drawing['conflicts'] == []

def test_depth_is_twice_the_edge_offset_and_different_offsets_are_a_conflict():
    from cwc_catalogue.postprocess.deliverables import _offset_depth

    def row(offset, page):
        reference = dict(rail_end='x0', measured_from='dimension_line', offset=offset, offset_unit='mm')
        edge = dict(value=100, unit='mm', edge_reference=reference, evidence=[dict(page=page, kind='detail')])
        return dict(edge_spacing=edge), dict(page=page)

    article = _article()
    _offset_depth(article, [row(30, 23), row(-30, 23)])  # signed in the calculation, absolute in the result
    assert article['depth']['value'] == 60 and article['missing_information'] == []
    none = _article()
    _offset_depth(none, [row(None, 23), (dict(edge_spacing=None), dict(page=22))])  # no offset printed
    assert none['depth'] is None and none['missing_information'] == ['depth']
    zero = _article()
    _offset_depth(zero, [row(0, 23)])  # a printed offset of 0 is a depth of 0
    assert zero['depth']['value'] == 0 and zero['missing_information'] == []
    different = _article()
    _offset_depth(different, [row(30, 23), row(25, 24)])  # same source level: no depth, the conflict
    assert different['depth'] is None and texts(different['conflicts']) == ['depth: 60 mm (p23) | 50 mm (p24)']

def test_one_printed_number_in_two_forms_is_not_a_conflict():
    from cwc_catalogue.postprocess.conflicts import merge_conflicts
    from cwc_catalogue.postprocess.deliverables import _same

    assert _same(dict(value='265', unit='g/m'), dict(value=265.0, unit='g/m'), 'weight')
    assert merge_conflicts([conflict('weight: 265 g/m (p84) | 265.0 g/m (p84)')]) == []

def test_sizes_read_under_several_names_are_one_conflict_and_sizes_of_two_pages_stay_a_conflict():
    from cwc_catalogue.postprocess.deliverables import _size_conflicts_once

    sizes = ['shape: 20.5 mm (p25) | 14.5 mm (p49)', 'constraint: 20.5 mm (p8) | 14.5 mm (p51)']
    article = dict(conflicts=[conflict(c) for c in [*sizes, 'material: PVC (p8) | Polyamide (p49)']])
    _size_conflicts_once(article)
    assert texts(article['conflicts']) == [
        'constraint: 20.5 mm (p8) | 14.5 mm (p51)',
        'material: PVC (p8) | Polyamide (p49)',
    ]

def test_a_table_size_is_the_constraint_and_sizes_of_one_page_are_all_kept():
    table = _article(size=_size(20.5, 49), nominal_size=_size(14.5, 51))
    pages = [({}, dict(page=49, view_type='table')), ({}, dict(page=51, view_type='profile_2d'))]
    _printed_constraint(table, pages)  # the table's size wins over the profile page's, with a conflict
    assert table['constraint']['value'] == 20.5 and texts(table['conflicts']) == [
        'constraint: 20.5 mm (p49) | 14.5 mm (p51)'
    ]
    rows = _article()
    rows['other']['size'] = dict(value='14.5 mm | 20.5 mm', unit=None, evidence=[dict(page=25)])  # one table
    _printed_constraint(rows)
    assert rows['constraint']['value'] == '14.5 mm | 20.5 mm'

def test_a_depth_from_a_table_is_kept_over_a_drawing_with_the_conflict():
    from cwc_catalogue.postprocess.deliverables import _offset_depth

    def row(offset, page, view):
        reference = dict(rail_end='x0', measured_from='dimension_line', offset=offset, offset_unit='mm')
        edge = dict(value=100, unit='mm', edge_reference=reference, evidence=[dict(page=page, kind='detail')])
        return dict(edge_spacing=edge), dict(page=page, view_type=view)

    article = _article()
    _offset_depth(article, [row(25, 24, 'assembly_section_2d'), row(30, 23, 'table')])
    assert article['depth']['value'] == 60 and texts(article['conflicts']) == ['depth: 60 mm (p23) | 50 mm (p24)']

def _row(page, other, conflicts=()):
    """One article row of a table on its page, with the values its detail read and the detail's conflicts."""
    row = dict(profile_id='G1', profile_role='gasket', label='G1', evidence_status='explicit', sources=[])
    row.update(other=other, missing_information=[], conflicts=list(conflicts), system=[], occurrence_id=f'o{page}')
    return row, dict(page=page, view_type='table', detail_id=f't{page}', title='t')

def test_values_differing_on_one_page_are_all_kept_and_only_two_pages_are_a_conflict():
    from cwc_catalogue.postprocess.deliverables import _merge

    infill = dict(value='28 mm', unit=None, evidence=[dict(page=22, kind='table')])
    rows = [_row(22, dict(infill_mm=infill), [conflict('infill_mm: 28 mm (p22) | 30 mm (p22)')])]
    record = _merge(rows)
    assert record['other']['infill_mm']['value'] == '28 mm | 30 mm' and record['conflicts'] == []
    rows.append(_row(58, dict(infill_mm=dict(infill, value='32 mm', evidence=[dict(page=58, kind='table')]))))
    record = _merge(rows)  # infills add up across pages: the part's infill_constraint, never a conflict (5.4.11)
    assert record['other']['infill_mm']['value'] == '28 mm | 30 mm | 32 mm' and record['conflicts'] == []
    width = dict(value='12 mm', unit=None, evidence=[dict(page=58, kind='table')])
    rows = [rows[0], _row(58, dict(infill_mm=infill, hole_width=width))]
    rows[0][0]['other']['hole_width'] = dict(width, value='10 mm', evidence=[dict(page=22, kind='table')])
    record = _merge(rows)  # another value of the same level on another page: none, with the question
    assert 'hole_width' not in record['other'] and texts(record['conflicts']) == [
        'hole_width: 10 mm (p22) | 12 mm (p58)'
    ]

def test_a_depth_printed_as_a_depth_is_kept_and_a_bare_size_is_a_constraint():
    stated = _article()
    stated['depth'] = dict(_size(50, 22), evidence=[dict(page=22, kind='detail', bbox=None, text='Depth 50 mm')])
    _printed_constraint(stated)
    assert stated['depth']['value'] == 50 and 'constraint' not in stated
    bare = _article()
    bare['depth'] = _size(9, 22)  # 'JM001 9 mm': a size by the label
    _printed_constraint(bare)
    assert bare['depth'] is None and bare['constraint']['value'] == 9

def test_a_piece_length_along_its_rail_is_its_depth():
    for text, value in (('100mm long Glass holder <no>', 100), ('IGU Toggle (<no>), L=50mm +Screw', 50)):
        piece = _article()
        piece['depth'] = dict(_size(value, 22), evidence=[dict(page=22, kind='detail', bbox=None, text=text)])
        _printed_constraint(piece)
        assert piece['depth']['value'] == value and 'constraint' not in piece
    gasket = _article()  # 'long' naming a side is no depth: the name's size, the only one, is the constraint
    gasket['depth'] = dict(
        _size(9, 22), evidence=[dict(page=22, kind='detail', bbox=None, text='Long side gasket 9 mm')]
    )
    _printed_constraint(gasket)
    assert gasket['depth'] is None and gasket['constraint']['value'] == 9

def test_sizes_read_as_depth_on_one_page_are_kept_as_printed():
    article = _article()
    article['depth'] = dict(value='6 mm | 8 mm', unit=None, evidence=[dict(page=22, kind='table', bbox=None)])
    _printed_constraint(article)
    assert article['depth'] is None and article['other']['size']['value'] == '6 mm | 8 mm'

def test_a_size_conflict_between_two_tables_leaves_no_size_even_if_a_drawing_prints_one():
    article = _article()
    article['depth'] = _size(14.5, 51)  # a size by the label in a drawing
    article['conflicts'] = [conflict('printed_size: 14.5 mm (p49) | 18.5 mm (p62)')]  # two tables disagree
    pages = [({}, dict(page=p, view_type='table')) for p in (49, 62)] + [({}, dict(page=51, view_type='x'))]
    _printed_constraint(article, pages)
    assert 'constraint' not in article

def test_values_of_one_page_printed_on_two_lines_are_kept_too():
    # #406: a value printed on two lines ('LA026\n(Black)') was not read back from the conflict text, so the
    # values of one page were dropped instead of kept 'a | b'
    from cwc_catalogue.postprocess.conflicts import find_conflict
    from cwc_catalogue.postprocess.deliverables import _merge

    found = find_conflict('glass_holder', [(dict(value='LA025'), 22), (dict(value='LA026\n(Black)'), 22)])
    record = _merge([_row(22, dict(glass_holder=dict(value='LA025', evidence=[dict(page=22)])), [found])])
    # a conflict's text is on one line (review 2026-12-16): the value read back from it too
    assert record['other']['glass_holder']['value'] == 'LA025 | LA026 (Black)' and record['conflicts'] == []

def test_sizes_named_in_other_ways_are_read_by_their_words():
    from cwc_catalogue.postprocess.deliverables import other_name

    assert other_name('Nominal gasket size', 'Inner gasket') == 'nominal_size'  # the gasket's own size
    assert other_name('Nominal gasket size', 'Glazing adaptor') == 'nominal_gasket_size'  # another part's
    assert other_name('section_height') == 'printed_height' and other_name('vertical_dimension') == 'printed_height'
    assert other_name('Width') == 'printed_width' and other_name('thickness') == 'size'
    assert other_name('gasket_size') == 'gasket_size' and other_name('width_in_name') == 'width_in_name'
    assert other_name('glass_thickness') == 'glass_thickness' and other_name('hole_diameter') == 'hole_diameter'
    assert other_name('edge_spacing') == 'edge_spacing' and other_name('length') == 'length'
    assert other_name('overall_section_height') == 'printed_height' and other_name('leg_thickness') == 'leg_thickness'
    assert other_name('glazing_joint_width') == 'glazing_joint_width'

def test_a_size_in_other_agreeing_with_the_constraint_is_dropped():
    from cwc_catalogue.postprocess.deliverables import _sizes_taken

    article = dict(
        constraint=dict(value=[5, 7], unit='mm'), other=dict(nominal_size=dict(value='6 mm'), size=dict(value='9 mm'))
    )
    _sizes_taken(article)  # engineer 2026-12-13: a nominal 6 mm inside 5-7 mm says nothing more
    assert article['other'] == dict(size=dict(value='9 mm'))
