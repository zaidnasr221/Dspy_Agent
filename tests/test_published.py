"""The two published deliverables: printed values as text, per-rail placements, and conflicts, missing fields
and evidence moved to questions.json."""

from cwc_catalogue.output.placement_values import placement
from cwc_catalogue.output.published import publish as _published
from helpers.conflicts import conflict, texts

REF = dict(page=3, kind='table', bbox=None, text='Description')

def _databases():
    article = dict(
        profile_id='A1',
        label='A1 IGU Toggle',
        profile_role='toggle',
        printed_role='IGU Toggle',
        depth=None,
        material=dict(value='EPDM', unit=None, bound=None, condition=None, evidence=[REF]),
        other=dict(
            description=dict(value='IGU Toggle', evidence=[REF]),
            spacing_span=dict(value='n.d'),  # a repeat span: not published
            length=dict(value=50.0, unit='mm'),
        ),
        occurrences=[dict(page=4), dict(page=3)],
        conflicts=[conflict('material: EPDM (p3) | Rubber (p5)')],
        missing_information=['depth'],
    )
    size_only = dict(
        article,
        profile_id='A2',
        label='6-7 mm',
        profile_role=None,
        printed_role=None,
        other={},
        conflicts=[],
        missing_information=[],
    )
    relation = dict(
        relation='fixed',
        relation_clarification=None,
        participants=[dict(article='A1', role='fixed_part'), dict(article='A2', role='host')],
        fastener_assigned=dict(article_id=None, type='screw'),
        page=4,
        conditions=['before curing'],
        evidence=[REF],
        missing_information=[],
    )
    row = dict(
        profile_id='A1',
        profile_role='toggle',
        rail='top',
        condition=None,
        edge_spacing=dict(x0=[100.0, 150.0], x1=[100.0, 150.0]),
        edge_spacing_rule=None,
        spacing=None,
        spacing_rule='d',
        spacing_span_rule='n.d',
        quantity=None,
        quantity_rule='As per toggle distribution',  # a printed rule
        pages=[4],
    )
    return (
        dict(catalogue='C', articles=[article, size_only]),
        dict(catalogue='C', assemblies=[relation]),
        dict(articles=[row]),
    )

def test_the_deliverables_hold_printed_values_and_the_review_holds_the_rest():
    articles, assemblies, review = publish(*_databases())
    first, second = articles['articles']
    assert (first['printed_role'], first['material'], first['pages']) == ('IGU Toggle', 'EPDM', [3, 4])
    # description is the name; the span is in the placement; a printed quantity rule is other.quantity_rule
    assert first['other'] == {'length': '50 mm', 'quantity_rule': 'As per toggle distribution'}
    assert first['placements'] == [
        dict(
            page=None,
            detail=None,
            rail='top',
            condition=None,
            edge_spacing=dict(x0=[100, 150], x1=[100, 150]),  # a number or [min, max] in mm, per end
            spacing='d',
            quantity=None,  # a rule is not a count (engineer)
        )
    ]
    assert second['printed_role'] is None  # no table or profile sheet prints a name
    assert assemblies['details'] == [
        dict(
            page=4,
            detail_id='p4',
            detail_title=None,
            view_type=None,
            position=None,
            system=None,
            relations=[
                dict(
                    relation='fixed',
                    participants=[
                        dict(profile_id='A1', name=None, role='fixed_part'),
                        dict(profile_id='A2', name=None, role='host'),
                    ],
                    fastener='screw',
                    note='before curing',
                )
            ],
            assembly_constraint_angle=[],
        )
    ]
    assert {(q['category'], q['message']) for q in review} >= {
        ('conflict', 'A1: material: EPDM (p3) | Rubber (p5)'),
        ('missing_information', 'A1: not printed: depth'),
    }
    assert 'evidence' not in {q['category'] for q in review}  # where each value was read is in references.json

def test_numbers_in_the_deliverables_are_positive():
    from cwc_catalogue.output.published import _text

    assert _text(dict(value=-30, unit='mm')) == '30 mm' and _text(dict(value='-12')) == '12'
    assert _text(dict(value='d/2 - 30')) == 'd/2 - 30'  # a printed rule keeps its sign

def publish(articles, assemblies, rows, unit='mm'):
    """The deliverables of rail rows written by hand: each row's placement first, as build_article_table sets it."""
    for row in rows['articles']:
        row.setdefault('placement', placement(row))
    return _published(articles, assemblies, rows, unit)

def _table(articles, rows):
    """The article table as build_article_table gives it: the rail rows, then a row per value they do not carry."""
    from cwc_catalogue.output.article_table import _printed_rows

    for row in rows['articles']:
        row['placement'] = placement(row)
    return dict(rows, articles=[*rows['articles'], *_printed_rows(articles, rows['articles'])])

def test_a_per_side_count_in_the_placements():
    articles, assemblies, rows = _databases()
    article = articles['articles'][0]
    # a count for 'each side' matches no rail row: its own placement under its printed condition
    article['quantity'] = dict(value=2.0, unit=None, bound='minimum', condition='DOUBLE GLAZING', per='side')
    row = rows['articles'][0]
    row.update(
        condition='DOUBLE GLAZING',
        edge_spacing=dict(x0=None, x1=None),
        quantity_rule=None,
        edge_spacing_rule=None,  # a dimension line with no offset printed is measured as printed (engineer)
    )
    first = publish(articles, assemblies, _table(articles, rows))[0]['articles'][0]
    assert first['placements'] == [
        dict(
            page=None,
            detail=None,
            rail='top',
            condition='DOUBLE GLAZING',
            edge_spacing=None,
            spacing='d',
            quantity=None,
        ),
        dict(
            page=None,
            detail=None,
            rail=None,
            condition='DOUBLE GLAZING',
            edge_spacing=None,
            spacing=None,
            quantity=[2, None],  # min 2
        ),
    ]
    assert first['other']['quantity_basis'] == 'side'  # what the count is per: in other, not a main field

def test_a_count_is_published_only_as_printed():
    articles, assemblies, rows = _databases()
    row = rows['articles'][0]
    row.update(quantity_rule=None, condition='DOUBLE GLAZING')
    side = dict(row, rail='left', spacing=300.0, spacing_bound='maximum', spacing_rule=None)
    side['edge_spacing'] = dict(x0=[100.0, 100.0], x1=[150.0, 150.0])
    rows['articles'].append(side)
    placements = publish(articles, assemblies, rows)[0]['articles'][0]['placements']
    assert [p['quantity'] for p in placements] == [None, None]  # never computed from edge spacing and spacing
    articles['articles'][0]['quantity'] = dict(value=2.0, bound='minimum', condition='DOUBLE GLAZING', per='side')
    placements = publish(articles, assemblies, _table(articles, rows))[0]['articles'][0]['placements']
    assert [p['quantity'] for p in placements] == [None, None, [2, None]]

def test_a_value_printed_under_two_conditions_keeps_both():
    from cwc_catalogue.postprocess.deliverables import _merge

    def read(condition, value, page):
        spacing = dict(value=value, unit='mm', bound='maximum', condition=condition, evidence=[])
        row = dict(profile_id='A1', profile_role='Toggle', label='Toggle A1', evidence_status='explicit', other={})
        return dict(row, sources=[], conflicts=[], missing_information=[], spacing=spacing), dict(
            page=page, detail_id='d'
        )

    merged = _merge([read('SINGLE GLAZING', 300.0, 22), read('DOUBLE GLAZING', 400.0, 23)])
    assert merged['spacing']['condition'] == 'SINGLE GLAZING' and texts(merged['conflicts']) == []
    assert [s['condition'] for s in merged['places']['spacing']] == ['DOUBLE GLAZING']
    articles, assemblies, rows = _databases()
    article = articles['articles'][0]
    article['spacing'] = dict(value=300.0, unit='mm', bound='maximum', condition='SINGLE GLAZING')
    article['places'] = dict(spacing=[dict(value=400.0, unit='mm', bound='maximum', condition='DOUBLE GLAZING')])
    placements = publish(articles, assemblies, _table(articles, dict(articles=[])))[0]['articles'][0]['placements']
    assert [(p['condition'], p['spacing']) for p in placements] == [
        ('SINGLE GLAZING', [None, 300]),  # max 300
        ('DOUBLE GLAZING', [None, 400]),
    ]

def test_a_part_without_an_article_id_appears_by_name_beside_a_numbered_or_a_named_part():
    articles, assemblies, rows = _databases()
    articles['articles'].append(dict(articles['articles'][0], profile_id=None, label='glass'))
    glass = dict(
        assemblies['assemblies'][0], participants=[dict(article='A1', role='x'), dict(article='glass', role='y')]
    )
    unnumbered = dict(
        assemblies['assemblies'][0], participants=[dict(article='glass', role='x'), dict(article='tape', role='y')]
    )
    assemblies['assemblies'] += [glass, unnumbered]
    rows['articles'].append(dict(rows['articles'][0], profile_id=None, profile_role='fixation_point'))
    published_articles, published_assemblies, review = publish(articles, assemblies, rows)
    assert [a['profile_id'] for a in published_articles['articles']] == ['A1', 'A2']  # no record for the glass
    [detail] = published_assemblies['details']
    assert [[(p['profile_id'], p['name']) for p in a['participants']] for a in detail['relations']] == [
        [('A1', None), ('A2', None)],
        [('A1', None), (None, 'glass')],
        [(None, 'glass'), (None, 'tape')],  # class with class: the Relation DB keeps it only when both are named
    ]

def test_a_part_without_an_article_id_is_published_by_its_read_name_not_an_internal_id():
    articles, assemblies, rows = _databases()
    # Two drawn glass panes: their labels are told apart internally ('glass (p11)'), never in the output.
    second = dict(article='glass (p11)', role='y', name='glass')
    assemblies['assemblies'].append(
        dict(assemblies['assemblies'][0], participants=[dict(article='A1', role='x'), second])
    )
    published = publish(articles, assemblies, rows)[1]['details'][0]['relations']
    assert [p['name'] for a in published for p in a['participants'] if p['profile_id'] is None] == ['glass']

def test_an_article_number_is_published_with_its_footnote_mark():
    articles, assemblies, rows = _databases()
    articles['articles'][0]['profile_id'] = 'A1*'
    rows['articles'][0]['profile_id'] = 'A1*'
    published = publish(articles, assemblies, rows)[0]['articles']
    assert published[0]['profile_id'] == 'A1*'

def test_the_printed_role_is_the_table_then_the_profile_sheet_name_never_a_drawing_label():
    from cwc_catalogue.postprocess.deliverables import _printed_role

    def row(description, role='Transom'):
        return dict(other=dict(description=dict(value=description)) if description else {}, profile_role=role)

    table, sheet, drawing = (dict(page=p, view_type=v) for p, v in ((3, 'table'), (8, 'profile_2d'), (9, 'x')))
    record = dict(conflicts=[])
    assert _printed_role(record, [(row(None, 'Mullion cap'), drawing)]) is None
    assert _printed_role(record, [(row('Transom 50'), table), (row('TRANSOM50'), sheet)]) == 'Transom 50'
    assert texts(record['conflicts']) == []  # case and spacing are the same name
    assert _printed_role(record, [(row('Transom 50'), table), (row(None, 'Rail'), sheet)]) == 'Transom 50'
    assert texts(record['conflicts']) == ['printed_role: Transom 50 (p3) | Rail (p8)']
    tied = dict(conflicts=[])
    other_table = dict(page=5, view_type='table')
    # same level, another name: the first is kept and the other is asked about (review 2026-12-16)
    assert _printed_role(tied, [(row('Transom 50'), table), (row('Rail'), other_table)]) == 'Transom 50'
    assert texts(tied['conflicts']) == ['printed_role: Transom 50 (p3) | Rail (p5)']
    part = dict(conflicts=[])  # a name holding another one is its full name: no question
    assert _printed_role(part, [(row('Clamp block'), table), (row('9mm Clamp block for 2 sides'), other_table)]) == (
        '9mm Clamp block for 2 sides'
    )
    assert part['conflicts'] == []
    one_page = dict(conflicts=[])  # two names on one page are both printed, not a conflict
    assert _printed_role(one_page, [(row('Transom 50'), table), (row('Rail'), table)]) == 'Transom 50 | Rail'
    assert texts(one_page['conflicts']) == []

def test_other_lengths_are_in_mm_and_other_units_counts_and_codes_stay_as_printed():
    articles, assemblies, rows = _databases()
    articles['articles'][0]['other'] = dict(
        length=dict(value=2.5, unit='cm'),  # converted
        printed_size=dict(value=-12, unit=None),  # no unit: the catalogue's, positive
        weight=dict(value=1.2, unit='kg/m'),
        pieces=dict(value=36, unit=None),
        die_no=dict(value=32466, unit=None),
    )
    other = publish(articles, assemblies, rows, 'cm')[0]['articles'][0]['other']
    assert other == dict(
        length='25 mm',
        printed_size='120 mm',
        weight='1.2 kg/m',
        pieces='36',
        die_no='32466',
        quantity_rule='As per toggle distribution',
    )

def test_a_calculated_zero_is_kept_and_asked_about():
    articles, assemblies, rows = _databases()
    articles['articles'][0]['depth'] = dict(value=0.0, unit='mm')
    rows['articles'][0]['edge_spacing'] = dict(x0=[0.0, 0.0], x1=[0.0, 0.0])
    published, _, review = publish(articles, assemblies, rows)
    first = published['articles'][0]
    assert (first['depth'], first['placements'][0]['edge_spacing']) == (0, dict(x0=[0, 0], x1=[0, 0]))
    assert {q['field'] for q in review if q['category'] == 'zero_value'} == {'depth', 'edge_spacing'}

def test_every_place_a_profile_id_was_read_is_a_reference():
    from cwc_catalogue.output.published import references

    articles, _, _ = _databases()
    articles['articles'][0]['occurrences'] = [
        dict(page=4, detail_title='Detail 1', view_type='section', label='A1'),
        dict(page=3, detail_title=None, view_type='table', label='A1'),
        dict(page=4, detail_title='Detail 1', view_type='section', label='A1'),  # read twice: one place
    ]
    found = references(articles)[0]
    assert found['profile_id'] == 'A1' and [r['page'] for r in found['references']] == [3, 4]

def test_values_are_numbers_or_ranges_and_rules_approximations_and_conditions_stay_text():
    from cwc_catalogue.output.published import _value
    from cwc_catalogue.output.placement_values import _edge

    assert _value(dict(value=[6, 13], unit='mm', bound='interval')) == [6, 13]
    assert _value(dict(value='Ø8', unit='mm')) == 8
    assert _value(dict(value=130, unit='mm', bound='minimum')) == [130, None]
    assert _value(dict(value=150, unit='mm', bound='approx')) == 'approx 150 mm'
    assert _value(dict(value=5, unit='mm', condition='for 6mm glass')) == '5 mm (for 6mm glass)'
    assert _value(dict(value='L - 92', unit=None)) == 'L - 92'
    one_end = dict(edge_spacing=dict(x0=[130.0, 180.0], x1=None))  # printed for one end: both ends
    assert _edge(one_end) == dict(x0=[130, 180], x1=[130, 180])
    single_and_rule = dict(
        edge_spacing=dict(x0=[130.0, 130.0], x1=[100.0, None]), edge_spacing_rule=dict(x1=[None, 'd/2 + 0'])
    )
    assert _edge(single_and_rule) == dict(x0=[130, 130], x1=[100, 'd/2'])  # a zero offset leaves the rule

def test_an_answer_fills_its_field_and_closes_its_question():
    from cwc_catalogue.output.published import apply_answers
    from cwc_catalogue.output.questions import not_printed, public, question

    published = publish(*_databases())[0]
    questions = [
        question('conflict', 'A1: constraint: 5 mm (p3) | 6 mm (p8)', {}, about=('A1', ['constraint'])),
        not_printed('A1', ['depth', 'color'], {}),
        question('conflict', 'A2: material: EPDM (p3) | PVC (p8)', {}, about=('A2', ['material'])),
    ]
    answers = [
        dict(profile_id='A1', field='constraint', value=5),
        dict(profile_id='A1', field='depth', value=60),
        dict(profile_id='A1', field='spacing', value=[None, 300], page=None, rail='top'),
    ]
    published, left = apply_answers(published, questions, answers)
    first = published['articles'][0]
    assert (first['constraint'], first['depth'], first['placements'][0]['spacing']) == (5, 60, [None, 300])
    assert [q['message'] for q in left] == ['A1: not printed: color', 'A2: material: EPDM (p3) | PVC (p8)']
    assert public(left)[0] == dict(category='missing_information', message='A1: not printed: color', provenance={})

def test_the_article_gives_every_main_field_first_one_value_or_the_different_ones():
    from cwc_catalogue.output.published import _summary
    from cwc_catalogue.output.placement_values import _empty

    top = _empty(rail='top', edge_spacing=dict(x0=[100, 150], x1=[100, 150]), spacing=[None, 300])
    left = _empty(rail='left', edge_spacing=dict(x0=[100, 150], x1=[100, 150]), spacing=[None, 400])
    counts = _empty(quantity=[2, None], quantity_basis='side')
    summary = _summary([top, left, counts])
    assert summary == dict(
        edge_spacing=dict(x0=[100, 150], x1=[100, 150]),  # one value
        spacing='max 300 mm | max 400 mm',  # different values: text
        quantity=[2, None],
        quantity_basis='side',
    )
    assert _summary([]) == dict(edge_spacing=None, spacing=None, quantity=None, quantity_basis=None)
    article = publish(*_databases())[0]['articles'][0]
    assert 'quantity_basis' not in article
    assert list(article)[:13] == [
        'profile_id',
        'printed_role',
        'profile_role',
        'depth',
        'constraint',
        'infill_constraint',
        'constraint_angle',
        'edge_spacing',
        'spacing',
        'quantity',
        'material',
        'finish',
        'color',
    ]

def test_an_answer_that_cannot_be_applied_is_a_question_and_the_others_are_applied():
    from cwc_catalogue.output.published import apply_answers

    published = publish(*_databases())[0]
    answers = [
        dict(profile_id='A1', field='depth'),  # no value
        dict(profile_id='A1', field='colour', value='Black'),  # no such field
        dict(profile_id='A9', field='depth', value=5),  # no such article
        dict(profile_id='A1', field='depth', value={'deep': 1}),  # the wrong shape
        dict(profile_id='A1', field='spacing', value=300, page=99),  # no such placement
        dict(profile_id='A1', field='constraint', value=5),  # applied
    ]
    published, left = apply_answers(published, [], answers)
    assert published['articles'][0]['constraint'] == 5 and published['articles'][0]['depth'] is None
    assert [q['category'] for q in left] == ['invalid_answer'] * 5

def test_an_answer_closes_only_the_questions_about_its_own_field_whatever_their_message():
    from cwc_catalogue.output.questions import close, question

    answer = dict(profile_id='A1', field='depth', value=60)
    depth = question('conflict', 'any wording', {}, about=('A1', ['depth']))
    rule = question('conflict', 'A1: depth: looks like depth', {}, about=('A1', ['depth_rule']))
    other = question('conflict', 'A1: depth: 50 mm (p3) | 60 mm (p8)', {}, about=('A10', ['depth']))
    free = question('source_or_model_question', 'A1: depth: a model note', {})
    assert close([depth, rule, other, free], answer) == [rule, other, free]

def test_a_zero_is_asked_about_once_and_text_ranges_and_marks_are_published_as_found():
    from cwc_catalogue.output.placement_values import _number
    from cwc_catalogue.output.published import _value, _zeros

    zero = dict(x0=[0, 0], x1=[0, 0])
    article = dict(profile_id='A1', pages=[3], depth=None, other={}, placements=[dict(edge_spacing=zero)] * 2)
    assert len(list(_zeros([article]))) == 1
    assert _value(dict(value='12-15 mm', unit=None)) == [12, 15]
    assert (_number(True), _number(False)) == ('yes', 'no')

def test_a_section_size_is_width_and_height_in_mm():
    articles, assemblies, rows = _databases()
    articles['articles'][0]['other'] = dict(
        section=dict(value='20 x 16', unit=None), tube=dict(value='2×1.6 cm', unit=None), note=dict(value='2 x d')
    )
    other = publish(articles, assemblies, rows, 'mm')[0]['articles'][0]['other']
    assert other['section'] == dict(width=20, height=16) and other['tube'] == dict(width=20, height=16)
    assert other['note'] == '2 x d'  # not two sizes: kept as printed

def test_every_text_is_lowercase_but_an_article_id():
    from cwc_catalogue.output.published import lowercase

    published = dict(catalogue='MX Toggle', articles=[dict(profile_id='SG011', printed_role='Central Gasket')])
    published['articles'][0]['other'] = dict(section=dict(width=20, height=16), finish='Anodised')
    done = lowercase(published)
    assert done['articles'][0] == dict(
        profile_id='SG011',
        printed_role='central gasket',
        other=dict(section=dict(width=20, height=16), finish='anodised'),
    )
    assembly = lowercase(dict(participants=[dict(profile_id='LA026', name=None, role='Glass Holder')], system='SG'))
    assert assembly == dict(participants=[dict(profile_id='LA026', name=None, role='glass holder')], system='SG')

def test_the_article_table_carries_every_value_so_each_placement_is_a_row():
    # #406: a value printed under another condition, which no rail row carries, is a row of the table itself
    from cwc_catalogue.output.article_table import build_article_table

    articles, assemblies, _ = _databases()
    article = articles['articles'][0]
    article['spacing'] = dict(value=300.0, unit='mm', bound='maximum', condition='SINGLE GLAZING')
    article['places'] = dict(spacing=[dict(value=400.0, unit='mm', bound='maximum', condition='DOUBLE GLAZING')])
    table = build_article_table(articles, [])
    printed = [row for row in table['articles'] if row['placement']]
    # each under its printed condition (the article's own value no longer loses it in an empty row)
    assert [(row['condition'], row['placement']['spacing']) for row in printed] == [
        ('SINGLE GLAZING', [None, 300]),
        ('DOUBLE GLAZING', [None, 400]),
    ]
    placements = publish(articles, assemblies, table)[0]['articles'][0]['placements']
    assert [(p['condition'], p['spacing']) for p in placements] == [
        ('SINGLE GLAZING', [None, 300]),
        ('DOUBLE GLAZING', [None, 400]),
    ]

def _placed(articles, assemblies, rows):
    first = publish(articles, assemblies, _table(articles, rows))[0]['articles'][0]
    return [{k: v for k, v in p.items() if k not in ('page', 'detail')} for p in first['placements']], first

def test_values_joined_on_one_page_add_no_placement_when_each_is_placed_under_their_condition():
    articles, assemblies, rows = _databases()
    articles['articles'][0]['spacing'] = dict(value='max 300 mm | max 400 mm', unit=None, condition='DOUBLE GLAZING')
    row = rows['articles'][0]
    row.update(condition='DOUBLE GLAZING', spacing=300.0, spacing_bound='maximum', spacing_rule=None)
    rows['articles'].append(dict(row, rail='left', spacing=400.0))
    placements, first = _placed(articles, assemblies, rows)
    assert [(p['rail'], p['spacing']) for p in placements] == [('top', [None, 300]), ('left', [None, 400])]
    assert first['spacing'] == 'max 300 mm | max 400 mm'
    # one of the two not placed: the joined value is a placement of its own under its condition
    rows['articles'].pop()
    placements, _ = _placed(articles, assemblies, rows)
    assert [(p['rail'], p['condition'], p['spacing']) for p in placements] == [
        ('top', 'DOUBLE GLAZING', [None, 300]),
        (None, 'DOUBLE GLAZING', 'max 300 mm | max 400 mm'),
    ]

def test_an_edge_spacing_printed_with_no_rail_is_a_placement_of_its_own_always_a_range():
    def edge(**fact):
        articles, assemblies, rows = _databases()
        articles['articles'][0]['edge_spacing'] = dict(fact, condition='SINGLE GLAZING')
        placements, _ = _placed(articles, assemblies, rows)
        assert placements[0]['edge_spacing'] == {'x0': [100, 150], 'x1': [100, 150]}  # the rail row
        assert [(p['rail'], p['condition']) for p in placements[1:]] == [(None, 'SINGLE GLAZING')]
        return placements[1]['edge_spacing']

    assert edge(value=[120.0, 180.0], unit='mm') == {'x0': [120, 180], 'x1': [120, 180]}
    assert edge(value='d/2', unit=None) == {'x0': ['d/2', 'd/2'], 'x1': ['d/2', 'd/2']}
    # its printed rail end only (as it is today; a rail row's single end holds for both ends)
    assert edge(value=100.0, unit='mm', edge_reference=dict(rail_end='x1')) == {'x0': None, 'x1': [100, 100]}
    # the value a rail row carries already is not placed again
    articles, assemblies, rows = _databases()
    articles['articles'][0]['edge_spacing'] = dict(value=[100.0, 150.0], unit='mm')
    assert len(_placed(articles, assemblies, rows)[0]) == 1

def test_counts_joined_on_one_page_add_no_placement_when_each_is_placed_with_what_it_is_per():
    articles, assemblies, rows = _databases()
    articles['articles'][0]['quantity'] = dict(
        value='2 per side | 4 per transom', unit=None, condition='DOUBLE GLAZING'
    )
    row = rows['articles'][0]
    row.update(condition='DOUBLE GLAZING', quantity=2, quantity_per='side', quantity_rule=None)
    rows['articles'].append(dict(row, rail='left', quantity=4, quantity_per='transom'))
    placements, first = _placed(articles, assemblies, rows)
    assert [(p['rail'], p['quantity']) for p in placements] == [('top', 2), ('left', 4)]
    assert first['quantity'] == '2 per side | 4 per transom'

def test_an_answered_number_is_positive_and_a_placement_answer_never_rewrites_its_condition():
    from cwc_catalogue.output.published import apply_answers

    published = publish(*_databases())[0]
    page = published['articles'][0]['placements'][0]['page']
    answers = [
        dict(profile_id='A1', field='constraint', value=-5),
        dict(profile_id='A1', field='condition', value='other glazing', page=page),
    ]
    published, left = apply_answers(published, [], answers)
    assert published['articles'][0]['constraint'] == 5 and [q['category'] for q in left] == ['invalid_answer']

def test_a_limit_printed_in_a_placed_value_is_kept():
    from cwc_catalogue.output.placement_values import _value

    assert _value(dict(value='max 300 mm')) == [None, 300] and _value(dict(value='min 10 mm')) == [10, None]
