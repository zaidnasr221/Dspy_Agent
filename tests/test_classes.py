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


def test_prompts_and_page_schema_only_change_for_piece_layout():
    fixture = Path(__file__).parent / 'fixtures' / 'prompts_before_flat_layout.json'
    expected = json.loads(fixture.read_text(encoding='utf-8'))
    actual = {name: getattr(agent, name) for name in
              ('READING_RULES', 'REVIEW_RULES', 'RELATION_RULES')}
    after = json.loads(fixture.with_name('prompts_after_phase3.json').read_text(encoding='utf-8'))
    assert actual['READING_RULES'] == after['READING_RULES']
    for name in ('REVIEW_RULES', 'RELATION_RULES'):
        assert actual[name] == expected[name]
    schema = PageResult.model_json_schema()
    roles = schema['$defs']['Node']['properties']['profile_role']['anyOf'][0]['enum']
    baseline = expected['page_schema']['$defs']['Node']['properties']['profile_role']['anyOf'][0]['enum']
    added = ['clip', 'glazing_bead', 'setting_block', 'angle', 'back_pan']
    assert roles == baseline[:-1] + added + baseline[-1:]
    roles[:] = [role for role in roles if role not in added]
    assert json.dumps(schema, ensure_ascii=False) == json.dumps(expected['page_schema'], ensure_ascii=False)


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
