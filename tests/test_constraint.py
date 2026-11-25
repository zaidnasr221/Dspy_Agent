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
    assert 'constraint' not in different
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


def test_the_article_table_shows_a_printed_size_as_constraint_not_depth():
    from test_article_table import measurement, project

    gasket = dict(
        profile_id='G300',
        profile_role='gasket',
        depth=None,
        constraint=dict(value=5.0, unit='mm', bound='exact', evidence=[]),
        occurrences=[dict(occurrence_id='entity:a', detail_id='detail:1', page=23)],
    )
    [row] = project([measurement('depth', 5, rail=None, condition=None, unit='mm')], [gasket])['articles']
    assert (row['depth'], row['constraint']) == (None, 5.0)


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


def test_a_depth_conflict_becomes_a_constraint_conflict_and_no_value_is_chosen():
    gasket = _article()
    gasket['depth'] = _size(5, 42)
    gasket['conflicts'] = ['depth: 5 mm (p42) | 6 mm (p43)', 'color: black (p42) | grey (p43)']
    _printed_constraint(gasket)
    assert gasket['depth'] is None and 'constraint' not in gasket
    assert gasket['conflicts'] == ['constraint: 5 mm (p42) | 6 mm (p43)', 'color: black (p42) | grey (p43)']


def test_the_article_table_shows_a_constraint_conflict():
    from test_article_table import project

    gasket = dict(
        profile_id='G300',
        profile_role='gasket',
        depth=None,
        constraint=None,
        conflicts=['constraint: 6 – 7 mm (p22) | 6 mm (p58)'],
        occurrences=[dict(occurrence_id='entity:a', detail_id='detail:1', page=22)],
    )
    [row] = project([], [gasket])['articles']
    assert row['constraint'] is None and row['conflicts'] == ['constraint: 6 – 7 mm (p22) | 6 mm (p58)']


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
    _offset_depth(none, [row(0, 23), (dict(edge_spacing=None), dict(page=22))])  # no offset printed
    assert none['depth'] is None and none['missing_information'] == ['depth']
    different = _article()
    _offset_depth(different, [row(30, 23), row(25, 24)])
    assert different['depth'] is None and different['conflicts'] == ['depth: 60 mm (p23) | 50 mm (p24)']
