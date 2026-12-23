"""infill_constraint: the infill a part is used with, from a selection table (engineer 2026-12-15)."""

from helpers.rows import article_row, detail_output, ref as _ref

def _publish(*outputs):
    from cwc_catalogue.output.article_table import build_article_table
    from cwc_catalogue.output.published import publish
    from cwc_catalogue.postprocess import deliverables as D

    article_db, relation_db = D.build('C', list(outputs))
    published, _, review = publish(article_db, relation_db, build_article_table(article_db, []))
    return published['articles'][0], [q['message'] for q in review]

def _infill(page, value, name='infill_mm'):
    return {name: dict(value=value, unit='mm', evidence=_ref(page, 'table', str(value)))}

def test_the_infill_column_is_the_parts_infill_constraint_as_printed():
    from cwc_catalogue.output.published import _infill_values
    from cwc_catalogue.postprocess.names import infill_name

    assert infill_name('infill_mm') and infill_name('glass_thickness') and infill_name('Infill')
    assert not infill_name('length_edge_as_per_infill_dim') and not infill_name('nominal_space')  # not an infill
    facts = [dict(value='6 mm | 9 (44.2) mm | 20 mm'), dict(value='6mm glass or composite sh. mm | 34.76', unit='mm')]
    # numbers in mm, text as printed (the column's unit is not part of a text cell), each value once
    assert _infill_values(facts, 'mm') == [6, '9 (44.2)', 20, '6mm glass or composite sh.', 34.76]
    assert _infill_values([], 'mm') is None

def test_a_range_is_one_infill_a_missing_limit_is_null_and_each_number_is_listed_once():
    from cwc_catalogue.output.published import _infill_values

    assert _infill_values([dict(value=[6, 8])], 'mm') == [[6, 8]]  # 6-8 mm, never the infills 6 and 8
    assert _infill_values([dict(value=[None, 10])], 'mm') == [[None, 10]]
    assert _infill_values([dict(value='6 | 6 mm | 6.0 | None'), dict(value=6.0)], 'mm') == [6]

def test_every_table_and_page_naming_the_part_adds_its_infills_with_no_conflict():
    p22 = detail_output(22, 'table', [article_row('o1', other=_infill(22, 6.0))])
    p23 = detail_output(23, 'table', [article_row('o2', other=_infill(23, 8.0))])
    article, questions = _publish(p22, p23)
    assert article['infill_constraint'] == [6, 8] and 'infill_mm' not in article['other']
    assert not any('infill' in q for q in questions)

def test_an_infill_name_with_no_number_stays_in_other():
    row = article_row('o1', other={'infill_type': dict(value='glass', unit=None, evidence=_ref(22, 'table', 'glass'))})
    article, _ = _publish(detail_output(22, 'table', [row]))
    assert article['infill_constraint'] is None and article['other']['infill_type'] == 'glass'

def _drawn(page, value, name='glazing_thickness'):
    fact = dict(value=value, unit='mm', evidence=_ref(page, 'detail', str(value)))
    return detail_output(page, 'assembly_section_2d', [article_row(f'o{page}', other={name: fact})])

def _listed(page, *values):
    return detail_output(page, 'table', [article_row(f't{i}', other=_infill(page, v)) for i, v in enumerate(values)])

def test_a_glass_thickness_on_a_drawing_is_looked_up_in_the_parts_selection_table():
    """In the table's list, or in one of its ranges, it is the same infill: nothing to add and nothing to ask."""
    for table, drawn in [
        ((28.0, 30.0), 30.0),
        (('22 - 26', '28 - 32'), 24.0),
        (('9 (44.2)', '10'), 9.0),
        (('<= 44',), 32.0),
    ]:
        article, questions = _publish(_listed(22, *table), _drawn(40, drawn))
        listed, _ = _publish(_listed(22, *table))
        assert article['infill_constraint'] == listed['infill_constraint'], (table, drawn)
        assert not any('infill' in q or 'glazing' in q for q in questions), (table, drawn)

def test_a_glass_thickness_on_a_drawing_that_the_table_does_not_list_is_a_question():
    article, questions = _publish(_listed(22, 28.0, 30.0), _drawn(40, 24.0))
    assert article['infill_constraint'] == [28, 30]  # the table's list stays
    [question] = [q for q in questions if 'infill' in q]
    assert '24 mm (p40)' in question and '28' in question and 'p22' in question

def test_a_glass_thickness_on_a_drawing_of_a_part_no_table_lists_is_its_infill():
    article, questions = _publish(_drawn(40, 24.0))
    assert article['infill_constraint'] == [24] and not any('infill' in q or 'glazing' in q for q in questions)
