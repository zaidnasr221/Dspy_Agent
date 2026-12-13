"""Printed angles (engineer): an article's constraint_angle from a table or a profile sheet, chosen like the
constraint; and the angles of an assembly drawing, each between the two parts its arms reach or for the whole
detail, published in relation_db.json detail by detail (docs/adr/0001)."""

from facade_dspy.catalogue import assembly
from facade_dspy.catalogue import deliverables as D
from facade_dspy.catalogue.angles import AsPrinted, angle_key, angle_values
from facade_dspy.contracts.schema import prune
from facade_dspy.output.article_table import build_article_table
from facade_dspy.output.published import publish
from helpers.rows import article_row, detail_output, ref as _ref, sized as _sized

def _output(page, view, rows, assemblies=(), angles=()):
    return detail_output(page, view, rows, assemblies, angles, 'CC' if view != 'table' else None)

def _row(occurrence, profile_id='G1', other=None, label=None):
    return article_row(occurrence, profile_id, 'mullion', label, other)

def _angle(value, page, kind='table', text=None, unit='°', bound=None):
    return dict(value=value, unit=unit, bound=bound, evidence=_ref(page, kind, text))

def _table(page):
    return dict(page=page, view_type='table', detail_id=f't{page}', title='t')

def test_an_angle_is_read_with_its_degree_sign_and_never_as_a_length():
    assert angle_key('90°') == (90.0,) and angle_key('0°-15°') == (0.0, 15.0) and angle_key(45, '°') == (45.0,)
    assert angle_key('22,5°') == (22.5,)  # a decimal comma is one angle
    assert angle_key('12', 'mm') is None and angle_key('L - 92') is None
    assert [key for key, _ in angle_values(dict(value='90°, 135°'))] == [(90.0,), (135.0,)]

def test_the_table_angle_is_the_constraint_angle_and_a_drawing_never_gives_it():
    article = _sized({'angle': _angle(90.0, 22)})
    D._printed_angle(article, [({}, _table(22))])
    assert (article['constraint_angle']['value'], article['constraint_angle']['unit']) == (90, '°')
    drawn = _sized({'angle': _angle(90.0, 30, 'detail')})
    D._printed_angle(drawn, [({}, dict(page=30, view_type='assembly_section_2d'))])
    assert 'constraint_angle' not in drawn and drawn['conflicts'] == []

def test_the_name_angle_agrees_with_the_angle_beside_the_shape_or_is_a_question():
    beside = _angle([0.0, 15.0], 22, bound='interval')
    inside = _sized({'angle': beside, 'angle_in_name': _angle(10.0, 22, 'detail')})
    D._printed_angle(inside, [({}, _table(22))])
    assert (inside['constraint_angle']['value'], inside['conflicts']) == ([0, 15], [])
    outside = _sized({'angle': beside, 'angle_in_name': _angle(45.0, 22, 'detail')})
    D._printed_angle(outside, [({}, _table(22))])
    assert outside['constraint_angle']['value'] == [0, 15]
    assert [(c['field'], {x['value'] for x in c['claims']}) for c in outside['conflicts']] == [
        ('constraint_angle', {'0 – 15 °', '45 °'})
    ]

def test_the_table_wins_and_an_agreeing_range_gives_the_range():
    rows = [({}, _table(22)), ({}, dict(page=58, view_type='profile_2d'))]
    both = _sized({'angle': _angle(10.0, 22), 'profile_angle': _angle([0.0, 15.0], 58, 'detail')})
    D._printed_angle(both, rows)
    assert both['constraint_angle']['value'] == [0, 15] and both['conflicts'] == []
    other = _sized({'angle': _angle(10.0, 22), 'profile_angle': _angle(45.0, 58, 'detail')})
    D._printed_angle(other, rows)
    assert other['constraint_angle']['value'] == 10 and other['conflicts'][0]['field'] == 'constraint_angle'

def test_the_constraint_angle_is_published_once():
    table = _output(22, 'table', [_row('o1', other={'angle': _angle('90°, 135°', 22, unit=None)})])
    article_db, assembly_db = D.build('C', [table])
    published, _, _ = publish(article_db, assembly_db, build_article_table(article_db, []))
    article = published['articles'][0]
    assert article['constraint_angle'] == '90° | 135°' and 'angle' not in article['other']

def _drawing_angle(value, between=None, page=46, unit='°', bound=None):
    return dict(
        property='angle',
        value=value,
        unit=unit,
        bound=bound,
        canonical_subject_id='d',
        canonical_between=between,
        provenance=dict(pdf_page=page, bbox=[0, 0, 1, 1]),
        evidence=f'{value}',
    )

def test_each_drawing_angle_is_kept_between_its_two_parts_or_for_the_whole_detail():
    refs = {'o1': 'M1', 'o2': 'T1', 'o3': 'M2'}
    nodes = {key: dict(label=name) for key, name in refs.items()}
    unresolved = []
    angles = [
        assembly._angle(_drawing_angle(90, ['o1', 'o2']), refs, nodes, unresolved),
        assembly._angle(_drawing_angle(90, ['o1', 'o3']), refs, nodes, unresolved),  # the same value: kept
        assembly._angle(_drawing_angle('90°-180°', None, unit=None), refs, nodes, unresolved),
        assembly._angle(_drawing_angle(45, ['o1', 'glass']), refs, nodes, unresolved),
    ]
    assert [(a['value'], [p['article'] for p in a['between'] or []]) for a in angles] == [
        (90, ['M1', 'T1']),
        (90, ['M1', 'M2']),
        ([90, 180], []),
        (45, []),  # a part that is not exported: for the detail, with the note
    ]
    assert angles[2]['bound'] == 'interval' and unresolved == [
        'angle 45: the parts it is between are not exported parts'
    ]

def test_an_angle_between_parts_not_of_its_detail_is_dropped_with_a_note():
    reply = dict(
        details=[dict(id='d1', bbox=[0, 0, 1, 1]), dict(id='d2', bbox=[0, 0, 1, 1])],
        nodes=[dict(id='n1', detail_id='d1', bbox=[0, 0, 1, 1]), dict(id='n2', detail_id='d2', bbox=[0, 0, 1, 1])],
        relations=[],
        measurements=[
            dict(subject='d1', property='angle', value=90, unit='°', bbox=[0, 0, 1, 1], between=['n1', 'n2'])
        ],
        tables=[],
        instructions=[],
        unresolved=[],
    )
    value, _ = prune(reply)
    assert value['measurements'][0]['between'] is None
    assert value['unresolved'] == ['angle 90 °: the parts it is between (n1, n2) are not two parts of its detail']

def test_assembly_db_lists_each_detail_with_its_system_relations_and_angles():
    relation = dict(
        assembly_id='r1',
        detail_id='d46assembly_section_2d',
        page=46,
        view_type='assembly_section_2d',
        relation='insertion',
        participants=[dict(article='M1', role='inserted_part'), dict(article='T1', role='host')],
        evidence=_ref(46, 'detail'),
        evidence_status='visual',
        inference_reason='drawn',
        system_part='CC',
    )
    angle = dict(
        value=90,
        unit='°',
        bound='exact',
        between=[dict(article='M1', occurrence_id='o1', name='M1'), dict(article='glass', name='glass')],
        evidence=_ref(46, 'detail'),
    )
    whole = dict(value=[90.0, 180.0], unit='°', bound='interval', between=None, evidence=_ref(46, 'detail'))
    rows = [_row('o1', 'M1'), _row('o2', 'T1'), _row('o3', None, label='glass')]
    drawing = _output(46, 'assembly_section_2d', rows, [relation], [angle, whole])
    only_angles = _output(49, 'assembly_section_2d', [_row('o4', 'M1')], [], [dict(whole, value=45)])
    article_db, assembly_db = D.build('C', [drawing, only_angles])
    _, published, review = publish(article_db, assembly_db, build_article_table(article_db, []))
    assert [(d['page'], d['system'], len(d['relations'])) for d in published['details']] == [
        (46, 'CC', 1),
        (49, 'CC', 0),
    ]
    assert published['details'][0]['assembly_constraint_angle'] == [
        dict(value=90, between=[dict(profile_id='M1', name=None), dict(profile_id=None, name='glass')]),
        dict(value=[90, 180], between=None),
    ]
    assert published['details'][1]['assembly_constraint_angle'] == [dict(value=45, between=None)]
    assert {q['message'] for q in review if q['message'].startswith('angle')} == {
        'angle 90 °: M1 / glass',
        'angle 90-180 °: the whole detail',
        'angle 45 °: the whole detail',
    }

def test_a_tolerance_or_a_list_of_allowed_angles_stays_as_printed():
    # engineer: '180±10°' and '10° 15° 22° (24°)' are not computed; angles that are each one angle are read one by one
    assert angle_values(dict(value='180±10', unit='°')) == [(AsPrinted('180±10°'), '180±10°')]
    assert angle_values(dict(value='10° 15°  20° 22° (24°)')) == [
        (AsPrinted('10° 15° 20° 22° (24°)'), '10° 15° 20° 22° (24°)')
    ]
    assert [key for key, _ in angle_values(dict(value='90°, 135°'))] == [(90.0,), (135.0,)]
    assert angle_values(dict(value='180±10', unit='mm')) == [] and angle_values(dict(value='VARIABLE')) == []

def test_an_angle_kept_as_printed_is_the_constraint_angle_and_agrees_only_with_itself():
    listed = '10° 15° 20° 22° (24°)'
    rows = [({}, _table(22)), ({}, dict(page=58, view_type='profile_2d'))]
    same = _sized({'angle': _angle(listed, 22, unit=None), 'profile_angle': _angle(listed, 58, 'detail', unit=None)})
    D._printed_angle(same, rows)
    assert same['constraint_angle']['value'] == listed and same['conflicts'] == []
    other = _sized({'angle': _angle(listed, 22, unit=None), 'profile_angle': _angle(15.0, 58, 'detail')})
    D._printed_angle(other, rows)
    assert other['constraint_angle']['value'] == listed and other['conflicts'][0]['field'] == 'constraint_angle'
    table = _output(22, 'table', [_row('o1', other={'angle': _angle('180±10', 22)})])
    article_db, assembly_db = D.build('C', [table])
    published, _, _ = publish(article_db, assembly_db, build_article_table(article_db, []))
    assert published['articles'][0]['constraint_angle'] == '180±10°'

def test_a_drawing_angle_with_a_tolerance_is_kept_as_printed():
    refs = {'o1': 'M1', 'o2': 'T1'}
    angle = assembly._angle(_drawing_angle('180±10', ['o1', 'o2']), refs, {key: {} for key in refs}, [])
    assert (angle['value'], angle['unit'], [p['article'] for p in angle['between']]) == ('180±10°', None, ['M1', 'T1'])

def test_a_word_printed_on_an_angle_arc_is_published_as_printed():
    from facade_dspy.catalogue.assembly import _angle
    from facade_dspy.output.published import _angle as published

    printed = dict(value='VARIABLE', unit=None, bound=None, canonical_between=None, provenance=dict(pdf_page=1))
    assert published(_angle(dict(printed, evidence='VARIABLE'), {}, {}, [])) == 'VARIABLE'

def test_angles_measured_on_drawings_are_all_kept_never_a_conflict():
    from facade_dspy.catalogue.deliverables import _merge

    def row(page, value):
        drawn = dict(value=value, unit='°', evidence=[dict(page=page, kind='table')])
        record = dict(profile_id='C1', profile_role='cover cap', label='C1', evidence_status='explicit', sources=[])
        record.update(
            other=dict(drawn_angle=drawn), missing_information=[], conflicts=[], system=[], occurrence_id=f'o{page}'
        )
        return record, dict(page=page, view_type='table', detail_id=f't{page}', title='t')

    record = _merge([row(22, 35), row(58, 20)])
    assert record['conflicts'] == [] and ' | ' in str(record['other']['drawn_angle']['value'])

def test_a_detail_angle_without_a_value_is_left_out_and_never_stops_the_export():
    from facade_dspy.output.published import publish

    angle = dict(value=None, between=None, evidence=[dict(page=1, kind='detail')])
    detail = dict(page=1, detail_id='d', detail_title='t', view_type='assembly_section_2d', position=None)
    relations = dict(catalogue='c', assemblies=[], details=[dict(detail, system='SG', angles=[angle])])
    published = publish(dict(catalogue='c', articles=[]), relations, dict(articles=[]))[1]
    assert all(not d['assembly_constraint_angle'] for d in published['details'])
