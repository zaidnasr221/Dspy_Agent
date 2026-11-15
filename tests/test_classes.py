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


def test_prompts_and_page_schema_unchanged():
    fixture = Path(__file__).parent / 'fixtures' / 'prompts_before_flat_layout.json'
    expected = json.loads(fixture.read_text(encoding='utf-8'))
    actual = {name: getattr(agent, name) for name in
              ('READING_RULES', 'REVIEW_RULES', 'RELATION_RULES')}
    assert actual | {'page_schema': PageResult.model_json_schema()} == expected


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
