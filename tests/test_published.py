"""The two published deliverables: printed values as text, per-rail placements, and conflicts, missing fields
and evidence moved to questions.json."""

from facade_dspy.output.published import publish

REF = dict(page=3, kind='table', bbox=None, text='Description')


def _databases():
    article = dict(
        profile_id='A1',
        label='A1 IGU Toggle',
        profile_role='toggle',
        article_type='piece',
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
        participants=[dict(article='A1', role='fixed_part'), dict(article='glass', role='host')],
        fastener_assigned=dict(article_id=None, type='screw'),
        page=4,
        conditions=['before curing'],
        evidence=[REF],
        missing_information=[],
    )
    row = dict(
        profile_id='A1',
        profile_role='toggle',
        article_type='piece',
        rail='top',
        condition=None,
        edge_spacing=dict(x0=[100.0, 150.0], x1=[100.0, 150.0]),
        edge_spacing_rule=None,
        spacing=None,
        spacing_rule='d',
        spacing_span_rule='n.d',
        quantity=None,
        quantity_rule='round((L - 150 - 150) / d + 1) per rail, L = rail length',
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
            quantity='round((L - 150 - 150) / d + 1) per rail, L = rail length',
        )
    ]
    assert second['name'] is None  # a bare size is not a name
    assert assemblies['assemblies'] == [
        dict(
            relation='fixed',
            participants=[
                dict(profile_id='A1', name=None, role='fixed_part'),
                dict(profile_id=None, name='glass', role='host'),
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
        ('evidence', 'fixed: A1 / glass'),
    }
