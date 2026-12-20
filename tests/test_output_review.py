"""Review of a replayed run's outputs (2026-12-16): values read under a field's name, general and specific
materials, two sizes beside the shape, printed names that hold one another, sizes printed with another
precision, article numbers with spaces, column names that are no value, sealing, composite and used-with
relations, blank cells and marked columns."""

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

def test_two_sizes_beside_the_shape_are_the_constraint_never_the_name_size():
    # a named width and a text beside the shape listing it with one more size: width x height (engineer 2026-12-16)
    other = dict(
        description=_fact('Cover cap 12.5mm for transoms', 3),
        width=_fact(50, 3, 'mm'),
        shape=_fact('Profile section; 50, 12.5', 3),
    )
    depth = dict(_fact(12.5, 3, 'mm'), evidence=ref(3, 'detail', 'Cover cap 12.5mm for transoms'))
    articles, _ = _build(detail_output(3, rows=[article_row('o1', role='cover cap', other=other, depth=depth)]))
    assert articles['G1']['constraint']['value'] == 'width 50 x height 12.5 mm'
    named = dict(description=_fact('Mullion 95mm', 3), width=_fact(50, 3, 'mm'))
    depth = dict(_fact(95, 3, 'mm'), evidence=ref(3, 'detail', 'Mullion 95mm'))
    articles, _ = _build(detail_output(3, rows=[article_row('o1', role='mullion', other=named, depth=depth)]))
    assert articles['G1']['constraint']['value'] == 50  # the name's 95 is no size of the shape
    assert articles['G1']['other']['size_in_name']['value'] == 95 and not articles['G1']['conflicts']
    listed = dict(width=_fact(12.8, 3, 'mm'), shape=_fact('Profile section; 12.8, 6, 11.2, 10°', 3))
    articles, _ = _build(detail_output(3, rows=[article_row('o1', other=listed)]))
    assert articles['G1']['constraint']['value'] == 12.8  # three sizes listed: no direction for any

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

def test_a_cell_printing_nothing_gives_no_value_and_no_lone_unit():
    row = article_row('o1', other=dict(ix=_fact('', 3, 'cm⁴'), wy=_fact('-', 3, 'cm³'), weight=_fact('284 g/m', 3)))
    articles, assemblies = deliverables.build('test', [detail_output(3, rows=[row])])
    published_db, _, _ = publish(articles, assemblies, dict(articles=[]))
    assert published_db['articles'][0]['other'] == {'mass_per_length': '284 g/m'}

def test_one_number_printed_with_another_precision_is_one_value():
    first = detail_output(3, rows=[article_row('o1', other=dict(ix=_fact('1785.6 cm⁴', 3)))])
    second = detail_output(3, view='profile_2d', rows=[article_row('o2', other=dict(ix=_fact('1785.60 cm⁴', 3)))])
    articles, _ = _build(first, second)
    assert articles['G1']['other']['ix']['value'] == '1785.6 cm⁴'

def test_marked_columns_are_the_applicability():
    other = dict(thermal_mullion=_fact('●', 3), non_thermal_transom=_fact('yes', 3), weight=_fact('284 g/m', 3))
    articles, assemblies = deliverables.build('test', [detail_output(3, rows=[article_row('o1', other=other)])])
    published_db, _, _ = publish(articles, assemblies, dict(articles=[]))
    assert published_db['articles'][0]['other'] == {
        'mass_per_length': '284 g/m',
        'applicability': 'thermal mullion | non thermal transom',
    }

def test_a_true_value_or_one_letter_read_alone_is_not_a_mark():
    # 'x' and 'yes' are marks only beside another marked column; a true/false value never is (review 2026-12-20)
    other = dict(thermal_break=dict(value=True, evidence=[]), colour_code=_fact('X', 3), weight=_fact('284 g/m', 3))
    articles, assemblies = deliverables.build('test', [detail_output(3, rows=[article_row('o1', other=other)])])
    published_db, _, _ = publish(articles, assemblies, dict(articles=[]))
    published = published_db['articles'][0]['other']
    assert 'applicability' not in published
    assert published['colour_code'] == 'X'

def test_a_letter_mark_in_a_column_other_articles_are_marked_in_is_the_applicability():
    rows = [
        article_row('o1', profile_id='A1', other=dict(system_a=_fact('x', 3))),
        article_row('o2', profile_id='A2', other=dict(system_a=_fact('x', 3), system_b=_fact('x', 3))),
    ]
    articles, assemblies = deliverables.build('test', [detail_output(3, rows=rows)])
    published_db, _, _ = publish(articles, assemblies, dict(articles=[]))
    other = {a['profile_id']: a['other'] for a in published_db['articles']}
    assert other['A1'] == {'applicability': 'system a'}  # one mark of its own, in a column of the matrix
    assert other['A2'] == {'applicability': 'system a | system b'}

def test_one_symbol_mark_alone_is_the_applicability():
    other = dict(system_a=_fact('●', 3))
    articles, assemblies = deliverables.build('test', [detail_output(3, rows=[article_row('o1', other=other)])])
    published_db, _, _ = publish(articles, assemblies, dict(articles=[]))
    assert published_db['articles'][0]['other'] == {'applicability': 'system a'}

def test_parts_used_together_for_an_infill_take_it_as_their_infill_constraint():
    rows = [article_row('o1', profile_id='A1'), article_row('o2', profile_id='A2')]
    pair = dict(
        assembly_id='r1',
        detail_id='d3table',
        page=3,
        relation='used_with',
        participants=[dict(article='A1', role='source'), dict(article='A2', role='target')],
        conditions=['4 mm infill'],
        evidence=ref(3),
        evidence_status='explicit',
    )
    articles, assemblies = deliverables.build('test', [detail_output(3, rows=rows, assemblies=[pair])])
    published_db, relations, _ = publish(articles, assemblies, dict(articles=[]))
    assert [a['infill_constraint'] for a in published_db['articles']] == [[4], [4]]
    assert relations['details'][0]['relations'][0]['relation'] == 'used_with'

def test_infills_used_with_are_gathered_once_each_and_survive_a_number_read_under_that_name():
    articles = [
        dict(profile_id='A1', other=dict(infill_used_with=dict(value=6, unit='mm'))),
        dict(profile_id='A2', other={}),
    ]

    def pair(condition, page):
        return dict(
            relation='used_with',
            page=page,
            participants=[dict(article='A1'), dict(article='A2')],
            conditions=[condition, None],
        )

    relations = [pair('4 mm infill', 3), pair('infill 9 (44.2)', 4), pair('4 mm infill', 5)]
    deliverables._infills_used_with(articles, relations)
    assert articles[0]['other']['infill_used_with']['value'] == '6 | 4 mm | 9 (44.2)'
    assert articles[1]['other']['infill_used_with']['value'] == '4 mm | 9 (44.2)'
    assert [e['page'] for e in articles[1]['other']['infill_used_with']['evidence']] == [3, 4, 5]

def test_a_printed_pairing_in_a_table_is_used_with():
    from cwc_catalogue.postprocess.catalogue_databases import _used_with

    table, drawing = dict(view_type='table'), dict(view_type='assembly_section_2d')
    printed = dict(basis='explicit_text', relation_clarification='Transom specified for the mullion')
    assert _used_with(printed, table) and not _used_with(printed, drawing)
    assert _used_with(dict(basis='drawing_reading', relation_clarification='Used with'), drawing)
    assert not _used_with(dict(basis='drawing_reading', relation_clarification='pivot'), table)

def test_a_name_size_in_a_table_comes_before_a_size_only_an_assembly_drawing_prints():
    named = dict(_fact(8, 3, 'mm'), evidence=ref(3, 'detail', 'Inner gasket 8mm'))
    table = detail_output(3, rows=[article_row('o1', other=dict(size_in_name=named))])
    drawn = dict(_fact(7, 30, 'mm'), evidence=ref(30, 'detail'))
    drawing = detail_output(30, view='assembly_section_2d', rows=[article_row('o2', other=dict(printed_size=drawn))])
    articles, _ = _build(table, drawing)
    assert articles['G1']['constraint']['value'] == 8

def test_one_partner_printed_beside_an_article_is_no_composite():
    rows = [
        article_row('o1', profile_id='G7', other=dict(profile=_fact('A1', 3))),
        article_row('o2', profile_id='A1', role='other'),
    ]
    _, assemblies = _build(detail_output(3, rows=rows))
    assert not [a for a in assemblies['assemblies'] if a['relation'] == 'composed']

def test_a_weight_per_piece_is_no_mass_per_length():
    row = article_row('o1', other=dict(weight=_fact('12 g/pc', 3)))
    articles, _ = _build(detail_output(3, rows=[row]))
    assert 'weight' in articles['G1']['other'] and 'mass_per_length' not in articles['G1']['other']

def test_the_parts_of_a_composite_are_not_also_used_with_it():
    rows = [
        article_row('o1', profile_id='K10', role='other', other=dict(profile=_fact('A1 | A2', 3))),
        article_row('o2', profile_id='A1', role='other'),
        article_row('o3', profile_id='A2', role='other'),
    ]
    pair = dict(
        assembly_id='r1',
        detail_id='d3table',
        page=3,
        relation='used_with',
        participants=[dict(article='K10', role='source'), dict(article='A1', role='target')],
        evidence=ref(3),
        evidence_status='explicit',
    )
    _, assemblies = _build(detail_output(3, rows=rows, assemblies=[pair]))
    assert [a['relation'] for a in assemblies['assemblies']] == ['composed']

def test_a_one_word_name_inside_another_is_another_name():
    from cwc_catalogue.postprocess.deliverables import _printed_role

    def row(description):
        return dict(other=dict(description=dict(value=description)), profile_role='other')

    record = dict(conflicts=[])
    first, second = dict(page=3, view_type='table'), dict(page=5, view_type='table')
    assert _printed_role(record, [(row('Cap'), first), (row('Cover cap'), second)]) == 'Cap'
    assert [c['field'] for c in record['conflicts']] == ['printed_role']

def test_the_publishing_caches_never_serve_a_changed_input(monkeypatch):
    from cwc_catalogue.postprocess import articles

    found, drawings, rest = rules.table_articles('A100 / A200')
    found.append('changed')  # a caller changing the lists it got
    assert rules.table_articles('A100 / A200')[0] == ['A100', 'A200']
    assert rules.literal_article('XYZ-12345')
    monkeypatch.setattr(rules, 'DRAWING_REFERENCE_PATTERNS', [r'XYZ-\d+'])  # another pattern, even as a list
    assert not rules.literal_article('XYZ-12345')
    table = dict(fields=[dict(header='Depth', value='50')], provenance={})
    assert [c['value'] for c in articles._cells_by_field(table)['depth']] == ['50']
    table['fields'].append(dict(header='Depth', value='60'))  # a cell added to the same table
    assert [c['value'] for c in articles._cells_by_field(table)['depth']] == ['50', '60']
    articles.clear_caches()
