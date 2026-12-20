"""Two sizes of a shape as its constraint (engineer): a width and a height the page names are
{"width": .., "height": ..}; two sizes printed 'a x b' with no names stay as printed. The same two sizes either
way round, or a range holding one, agree with no question (docs/adr/0001)."""

from cwc_catalogue.postprocess import deliverables as D
from cwc_catalogue.postprocess.lengths import pair_key
from cwc_catalogue.output.article_table import build_article_table
from cwc_catalogue.output.published import publish
from helpers.rows import article_row, detail_output as _output, ref as _ref

def _row(occurrence, **other):
    return article_row(occurrence, other=other)

def _size(value, page, kind='table', unit='mm', bound=None):
    return dict(value=value, unit=unit, bound=bound, evidence=_ref(page, kind))

def _publish(*outputs):
    article_db, relation_db = D.build('C', list(outputs))
    published, _, review = publish(article_db, relation_db, build_article_table(article_db, []))
    conflicts = [q['message'] for q in review if q['category'] == 'conflict']
    return published['articles'][0]['constraint'], conflicts

def test_two_sizes_are_named_or_kept_as_printed():
    assert pair_key('W 12 x H 8') == pair_key('H 8 x W 12') and pair_key('W 12 x H 8').ordered
    assert pair_key('12 x 8') == pair_key('8 x 12') and not pair_key('12 x 8').ordered
    assert pair_key('7-9') is None and pair_key('12/8') is None

def test_a_named_width_and_height_are_the_constraint():
    row = _row('o1', printed_width=_size(12.0, 22), printed_height=_size([6.0, 10.0], 22, bound='interval'))
    assert _publish(_output(22, 'table', [row])) == ({'width': 12, 'height': [6, 10]}, [])

def test_two_sizes_with_no_names_stay_as_printed_and_agree_either_way_round():
    first = _output(22, 'table', [_row('o1', printed_size=_size('12 x 8', 22))])
    assert _publish(first) == ('12 x 8 mm', [])
    second = _output(58, 'table', [_row('o2', printed_size=_size('8 x 12', 58))])
    assert _publish(first, second) == ('12 x 8 mm', [])  # the same two sizes: no question

def test_a_size_or_a_range_agreeing_with_two_sizes_gives_the_two_sizes():
    table = _output(22, 'table', [_row('o1', printed_size=_size(8.0, 22))])
    sheet = _output(
        58, 'profile_2d', [_row('o2', printed_width=_size(12.0, 58, 'detail'), printed_height=_size(8.0, 58, 'detail'))]
    )
    assert _publish(table, sheet) == ({'width': 12, 'height': 8}, [])
    unnamed = _output(22, 'table', [_row('o1', printed_size=_size('12 x 8', 22))])
    ranged = _output(
        58,
        'profile_2d',
        [
            _row(
                'o2',
                printed_width=_size(12.0, 58, 'detail'),
                printed_height=_size([6.0, 10.0], 58, 'detail', bound='interval'),
            )
        ],
    )
    assert _publish(unnamed, ranged) == ({'width': 12, 'height': [6, 10]}, [])  # 8 lies in 6-10

def test_other_two_sizes_are_a_question_and_the_table_is_kept():
    table = _output(22, 'table', [_row('o1', printed_size=_size('12 x 8', 22))])
    sheet = _output(58, 'profile_2d', [_row('o2', printed_size=_size('12 x 10', 58, 'detail'))])
    constraint, conflicts = _publish(table, sheet)
    assert constraint == '12 x 8 mm' and conflicts == ['G1: constraint: 12 x 8 mm (p22) | 12 x 10 mm (p58)']

def test_the_name_size_agrees_with_one_of_the_two_sizes_beside_the_shape():
    row = _row('o1', printed_size=_size('12 x 8', 22), size_in_name=_size(8.0, 22, 'detail'))
    assert _publish(_output(22, 'table', [row])) == ('12 x 8 mm', [])
    other = _row('o1', printed_size=_size('12 x 8', 22), size_in_name=_size(9.0, 22, 'detail'))
    assert _publish(_output(22, 'table', [other])) == ('12 x 8 mm', [])  # a name's size is never asked about
