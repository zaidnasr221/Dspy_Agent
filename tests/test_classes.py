import ast
import json
from pathlib import Path
from typing import get_args

from facade_dspy.contracts.schema import PageResult, ProfileRole
from facade_dspy.knowledge import rules
from facade_dspy.pipeline import agent


def test_roles_come_only_from_classes_json():
    classes = rules.knowledge('classes')['classes']
    assert get_args(ProfileRole) == (*classes, 'other')
    package = Path(agent.__file__).resolve().parents[1]
    for path in package.rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, (ast.List, ast.Tuple)):
                names = {item.value for item in node.elts
                         if isinstance(item, ast.Constant) and isinstance(item.value, str)}
                assert len(names.intersection(classes)) < 5, (path, node.lineno)


def test_page_schema_vocabularies_come_from_the_contract():
    """Structure only: prompt wording may change freely (a change to agent.py is caught by the
    checkpoint hash tests), but the page schema must offer exactly the roles and bounds of the contract."""
    page = PageResult.model_json_schema()['$defs']
    roles = page['Node']['properties']['profile_role']['anyOf'][0]['enum']
    assert roles == [*rules.knowledge('classes')['classes'], 'other'] == list(get_args(ProfileRole))
    bounds = page['Measurement']['properties']['bound']['anyOf'][0]['enum']
    assert bounds == ['exact', 'minimum', 'maximum', 'interval', 'approx']
    for name in ('READING_RULES', 'REVIEW_RULES', 'RELATION_RULES'):
        assert getattr(agent, name).strip(), name


def test_piece_layout_prompt_reads_notation_and_classes(monkeypatch):
    notation = rules.knowledge('spacing_notation')
    for key, markers in notation.items():
        if key.endswith('_markers') or key == 'symbol_examples':
            assert all(marker in agent.READING_RULES for marker in markers)
    assert all(name in agent.READING_RULES for name in rules.classes())
    original = rules.knowledge
    changed = dict(notation, edge_markers=[m for m in notation['edge_markers'] if m != 'first fixing'])
    monkeypatch.setattr(rules, 'knowledge',
                        lambda name: changed if name == 'spacing_notation' else original(name))
    assert 'first fixing' not in agent.render_reading_rules()


def test_every_class_has_description_and_article_type():
    for spec in rules.classes().values():
        assert spec['description'].strip()
        assert spec['article_type'] in {'bar', 'piece', 'parameter'}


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
