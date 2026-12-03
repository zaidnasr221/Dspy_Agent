"""Every size printed for an article is its constraint (engineering decision): a gasket's "5 mm", a range
"6-7 mm", a size read as its depth. depth is only 2 x |edge offset| (_offset_depth)."""

from facade_dspy.catalogue.deliverables import _printed_constraint

def _size(value, page, unit='mm', bound='exact'):
    return dict(value=value, unit=unit, bound=bound, evidence=[dict(page=page, kind='detail', bbox=None, text=None)])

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
    assert different['conflicts'] == ['constraint: 6 – 7 mm (p22) | 6 mm (p58)']

def test_words_are_not_a_constraint():
    article = _article(size=dict(value='Shadow box perimeter', unit=None, evidence=[]))
    _printed_constraint(article)
    assert 'constraint' not in article and article['conflicts'] == []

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
    from facade_dspy.catalogue.deliverables import nonnumeric_depth

    assert not nonnumeric_depth(dict(value=[6.0, 7.0], unit='mm', bound='interval'))
    assert nonnumeric_depth(dict(value='d/2', unit=None))
    assert not nonnumeric_depth(dict(value=50.0, unit='mm'))

def test_a_range_read_as_depth_and_another_printed_size_are_a_conflict():
    gasket = _article(nominal_size=_size(6, 58))
    gasket['depth'] = _size([6, 7], 22, bound='interval')
    _printed_constraint(gasket)
    assert 'constraint' not in gasket and gasket['depth'] is None
    assert gasket['conflicts'] == ['constraint: 6 – 7 mm (p22) | 6 mm (p58)']

def test_a_table_size_is_kept_over_a_drawing_size_with_a_conflict():
    article = _article(size=_size(5, 22), nominal_size=_size(6, 30))
    article['other']['nominal_size']['evidence'][0]['kind'] = 'table'
    _printed_constraint(article)
    assert article['constraint']['value'] == 6 and article['conflicts'] == ['constraint: 5 mm (p22) | 6 mm (p30)']

def test_a_depth_conflict_becomes_a_constraint_conflict_and_the_first_source_is_kept():
    gasket = _article()
    gasket['depth'] = _size(5, 42)
    gasket['conflicts'] = ['depth: 5 mm (p42) | 6 mm (p43)', 'color: black (p42) | grey (p43)']
    _printed_constraint(gasket)
    assert gasket['depth'] is None and gasket['constraint']['value'] == 5
    assert gasket['conflicts'] == ['constraint: 5 mm (p42) | 6 mm (p43)', 'color: black (p42) | grey (p43)']

def test_depth_is_twice_the_edge_offset_and_different_offsets_are_a_conflict():
    from facade_dspy.catalogue.deliverables import _offset_depth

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
    assert different['depth'] is None and different['conflicts'] == ['depth: 60 mm (p23) | 50 mm (p24)']

def test_one_printed_number_in_two_forms_is_not_a_conflict():
    from facade_dspy.catalogue.conflicts import consolidate_conflicts
    from facade_dspy.catalogue.deliverables import _same

    assert _same(dict(value='265', unit='g/m'), dict(value=265.0, unit='g/m'), 'weight')
    assert consolidate_conflicts(['weight: 265 g/m (p84) | 265.0 g/m (p84)']) == []

def test_sizes_differing_between_details_or_read_under_several_names_are_not_extra_conflicts():
    from facade_dspy.catalogue.deliverables import _sizes_by_detail

    sizes = ['shape: 20.5 mm (p25) | 14.5 mm (p49)', 'constraint: 20.5 mm (p8) | 14.5 mm (p51)']
    one_detail = dict(occurrences=[dict(size=dict(value=20.5, unit='mm'))], conflicts=list(sizes))
    _sizes_by_detail(one_detail)
    assert one_detail['conflicts'] == ['constraint: 20.5 mm (p8) | 14.5 mm (p51)']  # one conflict, not two
    each = [dict(size=dict(value=v, unit='mm')) for v in (20.5, 14.5)]
    two_details = dict(occurrences=each, conflicts=[*sizes, 'material: PVC (p8) | Polyamide (p49)'], constraint=None)
    _sizes_by_detail(two_details)
    assert two_details['conflicts'] == ['material: PVC (p8) | Polyamide (p49)']  # each detail has its own size

def test_a_depth_from_a_table_is_kept_over_a_drawing_with_the_conflict():
    from facade_dspy.catalogue.deliverables import _offset_depth

    def row(offset, page, view):
        reference = dict(rail_end='x0', measured_from='dimension_line', offset=offset, offset_unit='mm')
        edge = dict(value=100, unit='mm', edge_reference=reference, evidence=[dict(page=page, kind='detail')])
        return dict(edge_spacing=edge), dict(page=page, view_type=view)

    article = _article()
    _offset_depth(article, [row(25, 24, 'assembly_section_2d'), row(30, 23, 'table')])
    assert article['depth']['value'] == 60 and article['conflicts'] == ['depth: 60 mm (p23) | 50 mm (p24)']

def test_values_differing_on_one_page_are_all_kept_and_only_two_pages_are_a_conflict():
    from facade_dspy.catalogue.deliverables import _one_page

    conflicts = ['infill_mm: 28 mm (p22) | 30 mm (p22)', 'constraint: 6 mm (p22) | 7 mm (p58)']
    kept, one_page = _one_page(conflicts)
    assert kept == ['constraint: 6 mm (p22) | 7 mm (p58)'] and one_page == {'infill_mm': ['28 mm', '30 mm']}

def test_a_depth_printed_as_a_depth_is_kept_and_a_bare_size_is_a_constraint():
    stated = _article()
    stated['depth'] = dict(_size(50, 22), evidence=[dict(page=22, kind='detail', bbox=None, text='Depth 50 mm')])
    _printed_constraint(stated)
    assert stated['depth']['value'] == 50 and 'constraint' not in stated
    bare = _article()
    bare['depth'] = _size(9, 22)  # 'JM001 9 mm': a size by the label
    _printed_constraint(bare)
    assert bare['depth'] is None and bare['constraint']['value'] == 9

def test_sizes_read_as_depth_on_one_page_are_kept_as_printed():
    article = _article()
    article['depth'] = dict(value='6 mm | 8 mm', unit=None, evidence=[dict(page=22, kind='table', bbox=None)])
    _printed_constraint(article)
    assert article['depth'] is None and article['other']['size']['value'] == '6 mm | 8 mm'
