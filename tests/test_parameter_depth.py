"""A parameter (gasket, seal, tape...) is sized by the length printed beside it: that size is its depth."""

from facade_dspy.catalogue.deliverables import _parameter_depth


def _size(value, page, unit='mm', bound='exact'):
    return dict(value=value, unit=unit, bound=bound, evidence=[dict(page=page, kind='detail', bbox=None, text=None)])


def _article(article_type='parameter', depth=None, **other):
    return dict(article_type=article_type, depth=depth, other=other, conflicts=[], missing_information=['depth'])


def test_one_printed_size_becomes_the_parameter_depth():
    article = _article(size=_size(5, 22), nominal_size=_size(5, 58))
    _parameter_depth(article)
    assert (article['depth']['value'], article['depth']['bound']) == (5, 'exact')
    assert [e['page'] for e in article['depth']['evidence']] == [22, 58]
    assert article['missing_information'] == [] and article['conflicts'] == []


def test_a_printed_range_becomes_an_interval_depth():
    article = _article(size=_size([6, 7], 22, bound='interval'))
    _parameter_depth(article)
    assert (article['depth']['value'], article['depth']['bound']) == ([6, 7], 'interval')


def test_sizes_are_compared_in_mm():
    article = _article(size=_size(5, 1), nominal_size=_size(0.5, 2, unit='cm'))
    _parameter_depth(article)
    assert article['depth']['value'] == 5


def test_different_sizes_are_a_conflict_not_a_choice():
    article = _article(size=_size([6, 7], 22, bound='interval'), nominal_size=_size(6, 58))
    _parameter_depth(article)
    assert article['depth'] is None and article['missing_information'] == ['depth']
    assert article['conflicts'] == ['depth: 6 – 7 mm (p22) | 6 mm (p58)']


def test_only_parameters_without_a_depth_and_only_printed_lengths():
    piece = _article(article_type='piece', size=_size(5, 1))
    _parameter_depth(piece)
    assert piece['depth'] is None  # a piece's size is not its depth
    printed = dict(value=9, unit='mm', evidence=[])
    kept = _article(depth=printed, size=_size(5, 1))
    _parameter_depth(kept)
    assert kept['depth'] is printed  # a printed depth is never replaced
    word = _article(size=dict(value='Shadow box perimeter', unit=None, evidence=[]))
    _parameter_depth(word)
    assert word['depth'] is None and word['conflicts'] == []
