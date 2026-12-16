"""Review of a replayed run's outputs (2026-12-16): values read under a field's name, general and specific
materials, the size printed in a name, printed names that hold one another, sizes printed with another
precision, article numbers with spaces, column names that are no value, sealing and composite relations."""

from cwc_catalogue.knowledge import rules
from cwc_catalogue.output.published import publish
from cwc_catalogue.postprocess import deliverables
from cwc_catalogue.postprocess.articles import field_name
from helpers.rows import article_row, detail_output, ref

def _build(*outputs):
    articles, assemblies = deliverables.build('test', list(outputs))
    return {a['profile_id']: a for a in articles['articles']}, assemblies

def _fact(value, page, unit=None):
    return dict(value=value, unit=unit, evidence=ref(page))

def test_a_value_read_under_a_field_name_is_that_field():
    row = article_row('o1', other=dict(material=_fact('EPDM', 3)))
    articles, _ = _build(detail_output(3, rows=[row]))
    assert articles['G1']['material']['value'] == 'EPDM' and 'material' not in articles['G1']['other']

def test_a_general_material_beside_a_specific_one_is_that_one():
    table = detail_output(3, rows=[article_row('o1', material=_fact('EPDM', 3))])
    other_table = detail_output(5, rows=[article_row('o2', material=_fact('rubber', 5))])
    drawing = detail_output(7, view='assembly_section_2d', rows=[article_row('o3', material=_fact('Rubber', 7))])
    articles, _ = _build(table, other_table, drawing)
    assert articles['G1']['material']['value'] == 'EPDM'
    assert not [c for c in articles['G1']['conflicts'] if c['field'] == 'material']
    two = _build(table, detail_output(5, rows=[article_row('o2', material=_fact('PVC', 5))]))[0]
    assert two['G1']['material'] is None  # two specific materials of one level: a question, as before

def test_the_size_in_the_printed_name_is_the_constraint_and_the_others_stay_in_other():
    other = dict(description=_fact('Mullion 95mm', 3), width=_fact(50, 3, 'mm'))
    articles, _ = _build(detail_output(3, rows=[article_row('o1', role='mullion', other=other)]))
    article = articles['G1']
    assert article['constraint']['value'] == 95 and article['other']['printed_width']['value'] == 50
    assert not [c for c in article['conflicts'] if c['field'] == 'constraint']
    assert deliverables._name_size(dict(printed_role='Corner cleat 66x66x6.3mm', other={}, conflicts=[])) is False
    assert deliverables._name_size(dict(printed_role='Gasket 7-9 mm', other={}, conflicts=[])) is False

def test_the_description_question_is_the_printed_role_question():
    first = detail_output(3, rows=[article_row('o1', other=dict(description=_fact('Clamp block', 3)))])
    second = detail_output(5, rows=[article_row('o2', other=dict(description=_fact('Clamp block for 2 sides', 5)))])
    articles, _ = _build(first, second)
    assert articles['G1']['printed_role'] == 'Clamp block for 2 sides'
    assert not [c for c in articles['G1']['conflicts'] if c['field'] in ('description', 'printed_role')]

def test_sizes_printed_with_another_precision_are_one_size():
    first = detail_output(3, rows=[article_row('o1', other=dict(printed_size=_fact(19.49, 3, 'mm')))])
    second = detail_output(5, view='profile_2d', rows=[article_row('o2', other=dict(printed_size=_fact(19.5, 5)))])
    articles, _ = _build(first, second)
    assert articles['G1']['constraint']['value'] == 19.49 and not articles['G1']['conflicts']

def test_a_space_between_digits_is_no_part_of_an_article_number():
    outputs = [detail_output(3, rows=[article_row('o1', profile_id='100 200-4.5'), article_row('o2', 'VE 116')])]
    assert deliverables._compact_ids(outputs) == {'100 200-4.5': '100200-4.5'}  # letters keep their space
    assert set(_build(*outputs)[0]) == {'100200-4.5', 'VE 116'}

def test_the_page_a_table_points_to_is_no_value_of_the_article():
    row = article_row('o1', other=dict(page=_fact('78, 100', 3), weight=_fact('284 g/m', 3)))
    articles, assemblies = deliverables.build('test', [detail_output(3, rows=[row])])
    published_db, _, _ = publish(articles, assemblies, dict(articles=[]))
    [published] = published_db['articles']
    assert published['other'] == {'mass_per_length': '284 g/m'}
    assert field_name('Weight (g/m)') == 'mass_per_length' == field_name('Linear mass')

def test_a_seal_pressed_against_a_part_is_a_sealed_relation():
    assert rules.RELATION_OF['seals_against'] == 'sealed'

def test_a_composite_article_is_composed_of_the_articles_read_with_it():
    rows = [
        article_row('o1', profile_id='K10', role='other', other=dict(profile=_fact('A1 | A2', 3))),
        article_row('o2', profile_id='A1', role='other'),
        article_row('o3', profile_id='A2', role='other'),
    ]
    _, assemblies = _build(detail_output(3, rows=rows))
    [composed] = [a for a in assemblies['assemblies'] if a['relation'] == 'composed']
    assert [(p['article'], p['role']) for p in composed['participants']] == [
        ('K10', 'composite'),
        ('A1', 'component'),
        ('A2', 'component'),
    ]
    unknown = article_row('o1', profile_id='K10', role='other', other=dict(profile=_fact('A1 | Z9', 3)))
    _, assemblies = _build(detail_output(3, rows=[unknown, rows[1]]))
    assert not [a for a in assemblies['assemblies'] if a['relation'] == 'composed']  # Z9 is no article here
