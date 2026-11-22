"""How an article's internal part family (profile_role) is recognised, for any catalogue."""

import pytest
from facade_dspy.knowledge import rules
from facade_dspy.pipeline.agent import REVIEW_RULES
from facade_dspy.pipeline.agent import ARTICLE_TYPES, READING_RULES
from facade_dspy.contracts.schema import PageResult
from facade_dspy.pipeline import agent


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
    assert 'article id not printed' in item['missing_information'] and 'profile_role' not in item['missing_information']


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
    assert rules.head_class(text) == expected


def test_the_reviewer_does_not_report_a_null_role_that_another_page_prints():
    assert 'nor is a\n   role or type left null in this region when only another page prints it' in REVIEW_RULES


# The reader and the reviewer judge article_type by one definition, so a reviewer never reports a reading
# that follows the reading rules as an error (a gasket measured by length is a parameter).


def test_reader_and_reviewer_share_the_article_type_definition():
    assert ARTICLE_TYPES in READING_RULES and ARTICLE_TYPES in REVIEW_RULES
    assert '{article_types}' not in READING_RULES + REVIEW_RULES


def test_the_definition_decides_by_the_printed_description():
    for phrase in ('length that changes with the facade size', 'fixed printed length placed at intervals', 'gasket'):
        assert phrase in ARTICLE_TYPES


# test_classes.py


def test_page_schema_vocabularies_come_from_the_contract():
    """Structure only: prompt wording may change freely (a change to agent.py is caught by the
    checkpoint hash tests), but the page schema must offer exactly the roles and bounds of the contract."""
    page = PageResult.model_json_schema()['$defs']
    assert 'enum' not in page['Node']['properties']['profile_role']['anyOf'][0]  # the printed name, no classes
    bounds = page['Measurement']['properties']['bound']['anyOf'][0]['enum']
    assert bounds == ['exact', 'minimum', 'maximum', 'interval', 'approx']
    for name in ('READING_RULES', 'REVIEW_RULES', 'RELATION_RULES'):
        assert getattr(agent, name).strip(), name


def test_piece_layout_prompt_reads_notation_and_classes(monkeypatch):
    notation = rules.knowledge('spacing_notation')
    for key, markers in notation.items():
        if key.endswith('_markers') or key == 'symbol_examples':
            assert all(marker in agent.PIECE_LAYOUT_RULES for marker in markers)
    original = rules.knowledge
    changed = dict(notation, edge_markers=[m for m in notation['edge_markers'] if m != 'first fixing'])
    monkeypatch.setattr(rules, 'knowledge', lambda name: changed if name == 'spacing_notation' else original(name))
    assert 'first fixing' not in ''.join(agent.render_reading_rules())


def test_longest_synonym_wins_across_kind_and_label():
    assert rules.family({'kind': 'clip', 'label': 'toggle clip'}) == 'toggle'
    assert rules.family({'label': 'setting block'}) == 'setting_block'


def test_ambiguous_label_blocks_synonyms_and_preserves_explicit_role():
    node = {'label': 'Upper glass-holder (left)', 'kind': 'glass'}
    assert rules.family(node) is None
    assert rules.family(dict(node, profile_role='glass_support')) == 'glass_support'
    assert rules.family(dict(node, profile_role='toggle')) == 'toggle'
    assert rules.family({'label': 'glass'}) == 'glass'


def test_system_profiles_reference_only_known_classes():
    profiles = rules.knowledge('system_profiles')
    assert 'families' not in profiles
    known = set(rules.classes())
    for system in profiles['systems'].values():
        for field in ('signature', 'expected'):
            assert set(system[field]) <= known
    assert set(profiles['fastener_families']) <= known
    for field in ('system_only_families', 'axes'):
        for name, roles in profiles[field].items():
            if not name.startswith('_'):
                assert set(roles) <= known


def test_piece_layout_rules_go_only_to_pages_printing_spacing_words():
    from facade_dspy.knowledge.numbers import names_spacing

    assert names_spacing('Toggles 300 c/c') and names_spacing('2 per side') and not names_spacing('Mullion section')


def test_a_glass_holder_takes_its_family_from_what_it_does_to_the_glass():
    def part(i, label, article=None):
        return dict(canonical_id=i, canonical_component_id=article, label=label, kind='accessory', provenance={})

    def rel(source, predicate, target):
        return dict(
            canonical_source_id=source, canonical_predicate=predicate, canonical_target_id=target, graph_eligible=True
        )

    glass, block = part('g', 'glass'), part('b', 'setting block')
    carries, holds = part('h1', 'Glass holder', 'A1'), part('h2', 'Glass holder', 'A2')
    named, other_page = part('h3', 'Glass holder', 'A3'), part('h4', 'IGU Toggle', 'A3')
    unknown = part('h5', 'Glass holder', 'A5')
    entities = [glass, block, carries, holds, named, other_page, unknown]
    questions = rules.function_families(entities, [rel('h1', 'supports', 'b'), rel('g', 'clamped_by', 'h2')])
    assert [rules.family(e) for e in (carries, holds, named)] == ['glass_support', 'toggle', 'toggle']
    assert rules.family(unknown) is None and [q['category'] for q in questions] == ['part_function']
