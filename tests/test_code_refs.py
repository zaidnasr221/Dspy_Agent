"""Stable legacy references and relocation-safe package paths."""

import ast
from pathlib import Path
from facade_dspy.core import code_refs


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
                'Path(__file__).parent',
                'Path(__file__).resolve().parent',
                'Path(__file__).parents[1]',
                'Path(__file__).resolve().parents[1]',
            ):
                violations.append((str(path), node.lineno))
    assert violations == []


def test_new_checkpoints_depend_on_no_source_file(tmp_path):
    import json
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from facade_dspy.core.storage import read
    from helpers.pipeline import FakeBackend, pdf_file

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: FakeBackend([]))(
        pdf_url=pdf.as_uri()
    )
    jobs = read(Path(result.output_directory) / 'work' / 'queue.json')['jobs']
    specs = [json.loads(job['spec']) for job in jobs]
    assert {spec['stage'] for spec in specs} >= {'local_index', 'document_identity', 'region_extraction'}
    for spec in specs:
        assert not any(ref.startswith('code:') for ref in spec['inputs']), spec['stage']
        assert 'worker_code_sha256' not in spec
