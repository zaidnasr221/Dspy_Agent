"""The whole-code review of 2026-12-09 (A1-A4, B1-B20): each finding as the case that showed it."""

from cwc_catalogue.postprocess import deliverables as D
from cwc_catalogue.postprocess.conflicts import conflict_text, merge_conflicts
from cwc_catalogue.postprocess.lengths import length_key
from cwc_catalogue.postprocess.sizes import _width_height, nonnumeric_depth
from cwc_catalogue.knowledge import rules
from cwc_catalogue.output.article_table import build_article_table
from cwc_catalogue.output.published import apply_answers, publish
from helpers.rows import article_row, detail_output as _output, ref as _ref

def _row(page, other=None, label='G1', role='gasket', **values):
    return article_row(f'o{page}{len(values)}', role=role, label=label, other=other, **values)

def _edge(value, end, page, kind='table', view='table', reference=True):
    edge = dict(
        value=value,
        unit='mm',
        rail='top',
        condition=None,
        datum=None,
        edge_reference=dict(rail_end=end, measured_from='rail_end', offset=None) if reference else None,
        evidence=_ref(page, kind),
    )
    return _row(page, edge_spacing=edge), dict(page=page, view_type=view, detail_id=f'd{page}{end}', title='t')

def _publish(article_db, relation_db=None):
    relation_db = relation_db or dict(catalogue='C', assemblies=[], details=[])
    return publish(article_db, relation_db, build_article_table(article_db, []))

def _relation(note, page=4):
    return dict(
        assembly_id=f'r{note}',
        detail_id='d4',
        page=page,
        relation='fixed',
        participants=[dict(article='G1', role='fixed_part'), dict(article='glass', role='host')],
        evidence=_ref(page, 'detail'),
        missing_information=[note],
    )

def test_a1_each_relation_is_asked_about_and_angles_alone_do_not_stop_the_review():
    article_db, _ = D.build('C', [_output(4, rows=[_row(4)])])
    angle = dict(value=90, unit='°', bound='exact', between=None, evidence=_ref(4, 'detail'))
    details = [
        dict(detail_id='d4', page=4, detail_title='t', view_type=None, position=None, system=None, angles=[angle])
    ]
    _, _, review = _publish(article_db, dict(catalogue='C', assemblies=[], details=details))  # no relation
    assert not [q for q in review if q['message'].startswith('angle')]  # a printed angle is no question
    assemblies = [_relation('fastener not identified'), _relation('fastener engagement part not stated')]
    _, _, review = _publish(article_db, dict(catalogue='C', assemblies=assemblies, details=[]))
    assert sorted(q['message'] for q in review if q['category'] == 'unresolved') == [
        'G1 / glass: fastener engagement part not stated',
        'G1 / glass: fastener not identified',
    ]

def test_a2_an_end_given_to_a_value_without_a_reference_keeps_the_contract():
    rows = [_edge(100.0, None, 42, reference=False), _edge(150.0, 'x0', 42)]
    article_db, _ = D.build('C', [_output(42, rows=[row for row, _ in rows])])
    assert article_db['articles']  # never the whole catalogue left out
    record = D._merge(rows)
    assert record['edge_spacing']['edge_reference'] == dict(measured_from='rail_end', rail_end='x1')

def test_a3_an_edge_of_the_article_is_published_once_as_end_to_centre():
    article_db, _ = D.build('C', [_output(3, rows=[_row(3)])])
    article = article_db['articles'][0]
    reference = dict(rail_end=None, measured_from='dimension_line', offset=30.0, offset_unit='mm')
    article['edge_spacing'] = dict(value=130.0, unit='mm', edge_reference=reference, evidence=_ref(3))
    published = _publish(article_db)[0]['articles'][0]
    assert published['edge_spacing'] == {'x0': [130, 130], 'x1': [130, 130]}  # the offset is never added twice

def test_a4_an_edge_left_unresolved_is_no_reading():
    unresolved, printed = _edge(None, 'x0', 21, 'detail', 'assembly_section_2d'), _edge(80.0, 'x0', 21, 'detail')
    record = D._merge([unresolved, printed])
    assert record['edge_spacing']['value'] == 80.0 and record['conflicts'] == []

def _conflict(field, a, b, place=None):
    claims = [dict(value=a, pages=[1]), dict(value=b, pages=[2])]
    return dict(field=field, claims=claims, **(dict(place=place) if place else {}))

def test_b1_a_size_question_never_removes_another_fields_question():
    article = dict(conflicts=[_conflict('spacing', '300 mm', '400 mm'), _conflict('edge_spacing', '300 mm', '400 mm')])
    D._size_conflicts_once(article)
    assert [c['field'] for c in article['conflicts']] == ['spacing', 'edge_spacing']

def test_b2_a_stated_depth_left_null_keeps_its_own_question():
    def depth(value, page):
        fact = dict(value=value, unit='mm', evidence=_ref(page, 'table', f'Depth {value:g} mm'))
        return _row(page, depth=fact), dict(page=page, view_type='table', detail_id=f't{page}', title='t')

    rows = [depth(50.0, 42), depth(60.0, 43)]
    article = D._merge(rows)
    D._printed_constraint(article, rows)
    assert 'constraint' not in article and [c['field'] for c in article['conflicts']] == ['depth']

def test_b3_a_printed_range_or_diameter_read_as_depth_is_a_size_not_a_rule():
    assert not nonnumeric_depth(dict(value='6-7', unit='mm')) and not nonnumeric_depth(dict(value='Ø8'))
    assert nonnumeric_depth(dict(value='L - 92'))

def test_b4_b5_values_of_both_ends_and_of_one_end():
    same_page = D._merge([_edge(100.0, None, 42), _edge(150.0, 'x0', 42)])  # one page: both kept
    assert same_page['places']['edge_spacing'][0]['value'] == '150 mm | 100 mm'
    agree = D._merge([_edge(100.0, 'x0', 42), _edge(100.0, None, 43, 'detail', 'assembly_section_2d')])
    assert agree['edge_spacing']['value'] == 100.0  # the table's value stays the article's
    assert agree['edge_spacing']['edge_reference']['rail_end'] == 'x0'

def test_b6_each_place_is_its_own_question_and_says_where():
    x0, x1 = ['', 'edge top', None, 'x0'], ['', 'edge top', None, 'x1']
    merged = merge_conflicts([_conflict('edge_spacing', '100', '150', x0), _conflict('edge_spacing', '200', '250', x1)])
    assert [conflict_text(c) for c in merged] == [
        'edge_spacing (edge top, x0): 100 (p1) | 150 (p2)',
        'edge_spacing (edge top, x1): 200 (p1) | 250 (p2)',
    ]

def test_b7_the_table_name_wins_over_a_profile_sheet_on_its_page():
    sheet = (_row(22, role='Glazing gasket'), dict(page=22, view_type='profile_2d', detail_id='p', title='t'))
    table = (_row(22, role='Inner gasket'), dict(page=22, view_type='table', detail_id='t', title='t'))
    record = D._merge([sheet, table])
    assert record['printed_role'] == 'Inner gasket' and [c['field'] for c in record['conflicts']] == ['printed_role']

def test_b9_b10_a_spacing_range_and_an_edge_of_one_end_are_published_as_printed():
    article_db, _ = D.build('C', [_output(3, rows=[_row(3)])])
    article = article_db['articles'][0]
    article['spacing'] = dict(value=[300.0, 400.0], unit='mm', bound='interval', evidence=_ref(3))
    reference = dict(rail_end='x1', measured_from='rail_end')
    article['edge_spacing'] = dict(value=100.0, unit='mm', edge_reference=reference, evidence=_ref(3))
    published = _publish(article_db)[0]['articles'][0]
    assert published['spacing'] == [300, 400]
    assert published['edge_spacing'] == {'x0': None, 'x1': [100, 100]}

def test_b14_an_answer_closes_the_role_and_depth_questions():
    question = dict(
        category='numbered_glass_role',
        message='m',
        provenance={},
        _about=dict(profile_id='G1', fields=['profile_role']),
    )
    article_db, _ = D.build('C', [_output(3, rows=[_row(3)])])
    published = _publish(article_db)[0]
    _, open_questions = apply_answers(
        published, [question], [dict(profile_id='G1', field='profile_role', value='gasket')]
    )
    assert open_questions == []

def test_b15_a_value_at_another_place_in_one_detail_is_compared_with_the_others():
    row, output = _edge(100.0, 'x0', 42)
    row['places'] = dict(
        edge_spacing=[
            dict(row['edge_spacing'], value=150.0, edge_reference=dict(rail_end='x1', measured_from='rail_end'))
        ]
    )
    other_row, other_output = _edge(160.0, 'x1', 43)
    record = D._merge([(row, output), (other_row, other_output)])
    assert [c['place'][3] for c in record['conflicts']] == ['x1']  # x1: 150 (p42) and 160 (p43), one level

def test_b16_a_range_printed_high_to_low_is_the_same_range():
    assert length_key('9-7')[0] == (7.0, 9.0)

def test_b17_a_width_and_a_height_of_unknown_pages_are_not_joined():
    article = dict(other=dict(printed_width=dict(value=12.0, unit='mm'), printed_height=dict(value=8.0, unit='mm')))
    _width_height(article)
    assert 'printed_width_height' not in article['other']

def test_b18_a_step_a_drawing_or_a_page_label_is_no_article():
    assert not any(map(rules.literal_article, ['POSITION 1', 'Detail 3', 'Fig. 12', 'Page 4']))
    assert all(map(rules.literal_article, ['ALU 1234', 'EM070', 'VE 116']))

def test_b19_a_column_named_another_way_is_the_field():
    from cwc_catalogue.postprocess.articles import field_name

    assert [field_name(h) for h in ('Qty', 'Colour', 'Profile depth', 'C/C spacing')] == [
        'quantity',
        'color',
        'depth',
        'spacing',
    ]

def test_b20_an_answer_with_a_list_for_its_profile_id_is_a_question_not_a_crash():
    article_db, _ = D.build('C', [_output(3, rows=[_row(3)])])
    published = _publish(article_db)[0]
    _, questions = apply_answers(published, [], [dict(profile_id=['G1'], field='depth', value=5)])
    assert [q['category'] for q in questions] == ['invalid_answer']

def test_b12_a_table_size_without_a_unit_is_in_the_catalogue_unit():
    from cwc_catalogue.output.units import fill_row_units

    outputs = [_output(3, rows=[_row(3, other={'printed_size': dict(value='5', unit=None, evidence=_ref(3))})])]
    assert fill_row_units(outputs, 'cm') == 1
    article_db, _ = D.build('C', outputs)
    assert (article_db['articles'][0]['constraint']['value'], article_db['articles'][0]['constraint']['unit']) == (
        50,
        'mm',
    )

# --- C and D -----------------------------------------------------------------------------------------------

def _page():
    from helpers.pipeline import page_result

    return page_result(7)

def test_c1_a_reference_by_article_number_is_the_part_and_an_unknown_one_is_kept_for_review():
    from cwc_catalogue.contracts.normalize import normalize

    page = _page()
    page['relations'][0].update(source='A100', target='ghost')  # the connector by its number; no ghost part
    value, _ = normalize(page)
    assert value['relations'][0]['source'] == 'a'
    ghost = next(n for n in value['nodes'] if n['id'] == value['relations'][0]['target'])
    assert (ghost['kind'], ghost['label'], ghost['article_id']) == ('unresolved_reference', 'ghost', None)

def test_c5_a_word_in_another_language_drops_its_item_not_the_region():
    from cwc_catalogue.contracts.schema import prune, validate

    page = _page()
    box = page['nodes'][0]['bbox']
    page['nodes'][0]['kind'] = 'pièce'
    page['relations'][0]['predicate'] = 'fixé_à'

    def measured(prop, value):
        return dict(subject='a', property=prop, value=value, unit='mm', datum=None, condition=None, bbox=box)

    page['measurements'] = [measured('größe', 5.0), measured('depth', float('nan')), measured('depth', 50.0)]
    value, _ = prune(page)
    assert value['nodes'][0]['kind'] == 'unclassified' and value['relations'] == []
    assert [(m['property'], m['value']) for m in value['measurements']] == [('depth', 50.0)]
    validate(value, 7)  # the region stays

def test_c6_a_failed_job_with_a_new_spec_stays_failed_for_retry(tmp_path):
    from cwc_catalogue.core.queue import WorkQueue

    queue = WorkQueue(tmp_path / 'work')
    (tmp_path / 'work').mkdir(exist_ok=True)
    queue.register('j', 'stage', 'p0001', [], params=dict(a=1))
    queue.jobs['j']['status'] = 'failed'
    queue.register('j', 'stage', 'p0001', [], params=dict(a=2))
    assert queue.failed_jobs() == [('j', 'p0001')]

def test_c8_an_openai_reply_may_take_as_long_as_its_output_cap(tmp_path, monkeypatch):
    from cwc_catalogue.backends.budget import Budget
    from cwc_catalogue.backends.openai_api import OpenAIResponses

    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    backend = OpenAIResponses(tmp_path, Budget(tmp_path, 5, 0.5), 'gpt-6.1-sol')
    assert backend.timeout('', dict(max_output_tokens=24000)) == 720
    assert backend.timeout('/input_tokens', {}) == 60

def test_c13_an_empty_per_part_reference_names_no_part():
    from cwc_catalogue.contracts.schema import prune

    page = _page()
    box = page['nodes'][0]['bbox']
    page['measurements'] = [
        dict(subject='a', property='quantity', value=2, unit=None, datum=None, condition=None, bbox=box, per_node_id='')
    ]
    value, _ = prune(page)
    assert value['measurements'][0]['per_node_id'] is None

def test_d1_the_other_predicate_asks_for_the_clarification():
    assert 'relation_clarification' in rules.PREDICATES['other'][0]

def test_g1_one_value_written_two_ways_is_one_value_everywhere():
    def table(page, material):
        row = article_row(f'o{page}', material=dict(value=material, evidence=_ref(page)))
        return row, dict(page=page, view_type='table', detail_id=f't{page}', title='t')

    record = D._merge([table(22, 'Stainless'), table(58, 'Stainless steel')])  # was null, with no question
    assert record['material']['value'] == 'Stainless' and record['conflicts'] == []
    record = D._merge([table(22, 'EPDM'), table(58, 'PVC')])  # two values: still null, with the question
    assert record.get('material') is None and [c['field'] for c in record['conflicts']] == ['material']
