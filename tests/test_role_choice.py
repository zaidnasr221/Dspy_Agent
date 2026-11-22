"""How an article's internal part family (profile_role) is recognised, for any catalogue."""

import pytest

from facade_dspy.knowledge import rules
from facade_dspy.pipeline.agent import REVIEW_RULES


def test_a_gasket_whose_side_is_not_shown_is_gasket_and_a_shown_side_still_wins():
    assert rules.family(dict(kind='gasket', label='Gasket')) == 'gasket'
    assert rules.family(dict(kind='gasket', label='Inner gasket')) == 'gasket_internal'
    assert rules.family(dict(kind='gasket', label='outer glazing gasket')) == 'gasket_external'


def _node(**fields):
    return dict(
        dict(
            canonical_id='entity:n1',
            kind='profile',
            label='mullion profile',
            provenance={'pdf_page': 1, 'bbox': [0, 0, 1, 1]},
        ),
        **fields,
    )


def _record(profile_id='A1', rows=(), **fields):
    tables = [
        dict(
            provenance={'pdf_page': 2, 'bbox': [0, 0, 1, 1]},
            footnotes=[],
            fields=[dict(header='Reference', value=profile_id, unit=None)]
            + [dict(header=h, value=v, unit=u) for h, v, u in row],
        )
        for row in rows
    ]
    return dict(profile_id=profile_id, table_observations=tables, measurements=[], linked=[], **fields)


def _item(record, node):
    from facade_dspy.catalogue.assembly import _article

    return _article(record, [node], {}, set())


@pytest.mark.parametrize(
    'description, node, family',
    [
        ('Glass support', dict(profile_role='toggle', article_type='piece'), 'glass_support'),
        ('Self-drilling screw for pressure plate', dict(profile_role='pressure_plate', article_type='bar'), 'screw'),
    ],
)
def test_the_internal_family_comes_from_the_table_description_first(description, node, family):
    """The family is internal (system type, fastener checks) and never published, so it is no conflict."""
    item = _item(_record(rows=[[('Description', description, None)]]), _node(**node))
    assert item['profile_role'] == family and item['evidence_status'] == 'explicit'
    assert not [c for c in item['conflicts'] if c.startswith('profile_role')]


def test_a_part_without_a_printed_id_or_table_gets_no_role_or_type_from_its_shape():
    item = _item(dict(profile_id=None, measurements=[], linked=[]), _node(profile_role='mullion', article_type='bar'))
    assert (item['profile_role'], item['article_type'], item['evidence_status']) == ('other', None, 'visual')
    assert item['role_clarification'] == 'role not printed; drawn part read as profile'
    assert {'profile_role', 'article id not printed'} <= set(item['missing_information'])


def test_the_article_table_value_comes_first_and_a_drawing_value_is_a_conflict():
    drawn = dict(value=50, unit='mm', canonical_subject_id='entity:n1', provenance={'pdf_page': 1}, evidence='50')
    table = dict(value=52, unit='mm', source_header='Depth', provenance={'pdf_page': 2})
    item = _item(_record(depth=[drawn, table]), _node(profile_role='mullion', article_type='bar'))
    assert item['depth']['value'] == 52
    assert any(c.startswith('depth:') for c in item['conflicts'])


def test_a_printed_spacing_along_a_rail_makes_an_untyped_part_a_piece():
    from facade_dspy.catalogue.assembly import _printed_spacing_type

    item = dict(article_type=None, edge_spacing=dict(value=50, evidence=[dict(page=1)]), other={})
    _printed_spacing_type(item)
    assert item['article_type'] == 'piece'
    assert item['other']['article_type_basis']['value'] == 'printed spacing along a rail'
    typed = dict(article_type='bar', edge_spacing=dict(value=50, evidence=[]), other={})
    _printed_spacing_type(typed)
    assert typed['article_type'] == 'bar'  # a printed type is never replaced


def test_a_fixation_point_keeps_its_role_without_a_printed_id():
    item = _item(
        dict(profile_id=None, measurements=[], linked=[]), _node(kind='fixation_point', label='fixation point')
    )
    assert item['profile_role'] == 'fixation_point'


def test_a_part_whose_name_is_printed_keeps_its_role_and_type_without_an_id():
    node = _node(label='Mullion', profile_role='mullion', article_type='bar', evidence_status='explicit')
    item = _item(dict(profile_id=None, measurements=[], linked=[]), node)
    assert (item['profile_role'], item['article_type'], item['evidence_status']) == ('mullion', 'bar', 'explicit')
    assert 'article id not printed' in item['missing_information']


@pytest.mark.parametrize(
    'text, expected',
    [
        ('Gasket for transom', 'gasket'),
        ('Self-drilling screw for pressure plate', 'screw'),
        ('Pressure plate gasket', 'gasket'),
        ('IGU Toggle', 'toggle'),
        ('Inner gasket', 'gasket_internal'),
        ('Spacer (aluminium)', 'spacer'),
        ('Glazing block support', None),  # the head word names no class: no guess from a modifier
    ],
)
def test_a_table_description_names_the_class_of_its_head_word(text, expected):
    from facade_dspy.catalogue.assembly import _head_class

    assert _head_class(text) == expected


def test_the_reviewer_does_not_report_a_null_role_that_another_page_prints():
    assert 'nor is a\n   role or type left null in this region when only another page prints it' in REVIEW_RULES
