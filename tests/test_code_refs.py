"""Stable legacy references and relocation-safe package paths."""
import ast
from pathlib import Path
from facade_dspy.core import code_refs
from facade_dspy.queue import RETIRED_INPUTS


def test_nested_file_keeps_legacy_reference(tmp_path, monkeypatch):
    physical = tmp_path / 'pipeline' / 'agent.py'
    physical.parent.mkdir()
    physical.write_text('')
    monkeypatch.setattr(code_refs, 'PACKAGE_ROOT', tmp_path)
    monkeypatch.setattr(code_refs, 'LOGICAL_REF', {'pipeline/agent.py': 'program.py'})
    assert code_refs.code_ref(physical) == 'code:program.py'
    assert code_refs.code_path('code:program.py') == physical
    assert code_refs.code_file('program.py') == physical


def test_all_package_files_round_trip():
    paths = list(code_refs.PACKAGE_ROOT.rglob('*.py'))
    paths += list((code_refs.PACKAGE_ROOT / 'knowledge').glob('*.json'))
    assert paths
    for path in paths:
        assert code_refs.code_path(code_refs.code_ref(path)) == path.resolve()


def test_legacy_fixture_references_resolve():
    refs = set()
    for name in ('test_checkpoint_resume.py', 'test_replay_migration.py'):
        tree = ast.parse((Path(__file__).parent / name).read_text(encoding='utf-8-sig'))
        refs.update(node.value for node in ast.walk(tree)
                    if isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node.value.startswith('code:'))
    assert refs
    # The migration fixture deliberately includes a removed historical module.
    assert {ref for ref in refs if ref in RETIRED_INPUTS} == {'code:manufacturers.py'}
    for ref in refs - RETIRED_INPUTS:
        assert code_refs.code_path(ref).is_file(), ref


def test_package_paths_are_centralized():
    violations = []
    for path in code_refs.PACKAGE_ROOT.rglob('*.py'):
        if path == Path(code_refs.__file__):
            continue
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        for node in ast.walk(tree):
            text = ast.unparse(node)
            if isinstance(node, ast.Call) and text.startswith('Path(__file__).with_name('):
                violations.append((str(path), node.lineno))
            if isinstance(node, (ast.Attribute, ast.Subscript)) and text in (
                'Path(__file__).parent', 'Path(__file__).resolve().parent',
                'Path(__file__).parents[1]', 'Path(__file__).resolve().parents[1]'):
                violations.append((str(path), node.lineno))
    assert violations == []
