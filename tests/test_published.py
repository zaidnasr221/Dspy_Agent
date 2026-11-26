"""The two published deliverables: printed values as text, per-rail placements, and conflicts, missing fields
and evidence moved to questions.json."""

from facade_dspy.output.published import publish

REF = dict(page=3, kind='table', bbox=None, text='Description')


def _databases():
    article = dict(
        profile_id='A1',
        label='A1 IGU Toggle',
        profile_role='toggle',
        depth=None,
        material=dict(value='EPDM', unit=None, bound=None, condition=None, evidence=[REF]),
        other=dict(
            description=dict(value='IGU Toggle', evidence=[REF]),
            spacing_span=dict(value='n.d'),  # already in the placement
            length=dict(value=50.0, unit='mm'),
        ),
        occurrences=[dict(page=4), dict(page=3)],
        conflicts=['material: EPDM (p3) | Rubber (p5)'],
        missing_information=['depth'],
    )
    size_only = dict(article, profile_id='A2', label='6-7 mm', other={}, conflicts=[], missing_information=[])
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
    assert (first['name'], first['material'], first['pages']) == ('IGU Toggle', 'EPDM', [3, 4])
    assert first['other'] == {'length': '50 mm'}  # description is the name; the span is in the placement
    assert first['placements'] == [
        dict(
            rail='top',
            condition=None,
            edge_spacing='100-150 mm',
            spacing='d',
            spacing_span='n.d',
            quantity='As per toggle distribution',
        )
    ]
    assert second['name'] is None  # a bare size is not a name
    assert assemblies['assemblies'] == [
        dict(
            relation='fixed',
            participants=[
                dict(profile_id='A1', name=None, role='fixed_part'),
                dict(profile_id='A2', name=None, role='host'),
            ],
            fastener='screw',
            system=None,
            page=4,
            note='before curing',
        )
    ]
    assert {(q['category'], q['message']) for q in review} >= {
        ('conflict', 'A1: material: EPDM (p3) | Rubber (p5)'),
        ('missing_information', 'A1: not printed: depth'),
        ('evidence', 'A1'),
        ('evidence', 'fixed: A1 / A2'),
    }


def test_numbers_in_the_deliverables_are_positive():
    from facade_dspy.output.published import _text

    assert _text(dict(value=-30, unit='mm')) == '30 mm' and _text(dict(value='-12')) == '12'
    assert _text(dict(value='d/2 - 30')) == 'd/2 - 30'  # a printed rule keeps its sign


def test_an_unprinted_offset_and_a_per_side_count_in_the_placements():
    articles, assemblies, rows = _databases()
    article = articles['articles'][0]
    # a count for 'each side' matches no rail row: its own placement under its printed condition
    article['quantity'] = dict(value=2.0, unit=None, bound='minimum', condition='DOUBLE GLAZING', per='side')
    row = rows['articles'][0]
    row.update(
        condition='DOUBLE GLAZING',
        edge_spacing=dict(x0=None, x1=None),
        quantity_rule=None,
        edge_spacing_rule=dict(x0=['100.0 + offset not printed', None], x1=['100.0 + offset not printed', None]),
    )
    first = publish(articles, assemblies, rows)[0]['articles'][0]
    assert first['placements'] == [
        dict(rail='top', condition='DOUBLE GLAZING', edge_spacing=None, spacing='d', spacing_span='n.d', quantity=None),
        dict(
            rail=None,
            condition='DOUBLE GLAZING',
            edge_spacing=None,
            spacing=None,
            spacing_span=None,
            quantity='min 2 per side',
        ),
    ]


def test_a_count_not_printed_comes_from_the_edge_spacing_and_spacing():
    articles, assemblies, rows = _databases()
    row = rows['articles'][0]
    row.update(quantity_rule=None, condition='DOUBLE GLAZING')
    side = dict(row, rail='left', spacing=300.0, spacing_bound='maximum', spacing_rule=None)
    side['edge_spacing'] = dict(x0=[100.0, 100.0], x1=[150.0, 150.0])
    rows['articles'].append(side)
    placements = publish(articles, assemblies, rows)[0]['articles'][0]['placements']
    assert [p['quantity'] for p in placements] == [
        'ceil((L - 2 × E) / d) + 1, E = 100-150 mm',  # L: the rail length the engineer enters
        'ceil((L - E0 - E1) / d) + 1, E0 = 100 mm, E1 = 150 mm, d = max 300 mm',  # a bound is not a divisor
    ]
    # a count printed for the condition (a table, or a note on the drawing) is taken as printed
    articles['articles'][0]['quantity'] = dict(value=2.0, bound='minimum', condition='DOUBLE GLAZING', per='side')
    placements = publish(articles, assemblies, rows)[0]['articles'][0]['placements']
    assert [p['quantity'] for p in placements] == [None, None, 'min 2 per side']
    # a count printed with no condition holds for every condition
    articles['articles'][0]['quantity'] = dict(value=4.0, condition=None)
    placements = publish(articles, assemblies, rows)[0]['articles'][0]['placements']
    assert [p['quantity'] for p in placements] == [None, None, '4']


def test_a_spacing_range_is_named_d_in_the_count():
    from facade_dspy.output.published import _count_formula

    assert _count_formula('20 mm', '250-300 mm') == 'ceil((L - 2 × E) / d) + 1, E = 20 mm, d = 250-300 mm'
    assert _count_formula('20 mm', '300 mm') == 'ceil((L - 2 × E) / 300) + 1, E = 20 mm'


def test_a_value_printed_under_two_conditions_keeps_both():
    from facade_dspy.catalogue.deliverables import _merge

    def read(condition, value, page):
        spacing = dict(value=value, unit='mm', bound='maximum', condition=condition, evidence=[])
        row = dict(profile_id='A1', profile_role='Toggle', label='Toggle A1', evidence_status='explicit', other={})
        return dict(row, sources=[], conflicts=[], missing_information=[], spacing=spacing), dict(
            page=page, detail_id='d'
        )

    merged = _merge([read('SINGLE GLAZING', 300.0, 22), read('DOUBLE GLAZING', 400.0, 23)])
    assert merged['spacing']['condition'] == 'SINGLE GLAZING' and merged['conflicts'] == []
    assert [s['condition'] for s in merged['places']['spacing']] == ['DOUBLE GLAZING']
    articles, assemblies, rows = _databases()
    article = articles['articles'][0]
    article['spacing'] = dict(value=300.0, unit='mm', bound='maximum', condition='SINGLE GLAZING')
    article['places'] = dict(spacing=[dict(value=400.0, unit='mm', bound='maximum', condition='DOUBLE GLAZING')])
    placements = publish(articles, assemblies, dict(articles=[]))[0]['articles'][0]['placements']
    assert [(p['condition'], p['spacing']) for p in placements] == [
        ('SINGLE GLAZING', 'max 300 mm'),
        ('DOUBLE GLAZING', 'max 400 mm'),
    ]


def test_a_part_without_a_printed_article_id_and_its_relations_are_not_published():
    articles, assemblies, rows = _databases()
    articles['articles'].append(dict(articles['articles'][0], profile_id=None, label='glass'))
    glass = dict(
        assemblies['assemblies'][0], participants=[dict(article='A1', role='x'), dict(article='glass', role='y')]
    )
    assemblies['assemblies'].append(glass)
    rows['articles'].append(dict(rows['articles'][0], profile_id=None, profile_role='fixation_point'))
    published_articles, published_assemblies, review = publish(articles, assemblies, rows)
    assert [a['profile_id'] for a in published_articles['articles']] == ['A1', 'A2']
    assert [[p['profile_id'] for p in a['participants']] for a in published_assemblies['assemblies']] == [['A1', 'A2']]
    assert not any('glass' in q['message'] for q in review)


def test_an_article_number_is_published_with_its_footnote_mark():
    articles, assemblies, rows = _databases()
    articles['articles'][0]['profile_id'] = 'A1*'
    rows['articles'][0]['profile_id'] = 'A1*'
    published = publish(articles, assemblies, rows)[0]['articles']
    assert published[0]['profile_id'] == 'A1*'
