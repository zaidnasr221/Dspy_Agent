"""Stable legacy references and relocation-safe package paths."""

import ast
from pathlib import Path
from facade_dspy.core import code_refs
from facade_dspy.core.queue import RETIRED_INPUTS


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
        refs.update(
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith('code:')
        )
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
                'Path(__file__).parent',
                'Path(__file__).resolve().parent',
                'Path(__file__).parents[1]',
                'Path(__file__).resolve().parents[1]',
            ):
                violations.append((str(path), node.lineno))
    assert violations == []


def test_compat_table_is_frozen():
    """Checkpoints now depend on reading contracts, not source bytes (core/reading_contract.py), so the
    source-hash table only lets runs written before that migrate once. It never gets new entries: it must
    stay exactly the recorded history (the frozen fixture plus its two relocation layers)."""
    import json
    from facade_dspy.core import checkpoint_compat

    frozen = json.loads(
        (Path(__file__).parent / 'fixtures' / 'checkpoint_compat_frozen.json').read_text(encoding='utf-8')
    )
    expected = {ref: tuple(tuple(hashes) for hashes in pair) for ref, pair in frozen.items()}
    fixtures = Path(__file__).parent / 'fixtures'
    for name in ('checkpoint_relocation_hashes.json', 'checkpoint_flat_layout_hashes.json'):
        for ref, hashes in json.loads((fixtures / name).read_text(encoding='utf-8')).items():
            old, accepted = expected[ref]
            expected[ref] = (old, accepted + tuple(hashes))
    assert checkpoint_compat.CHECKPOINT_UPGRADES == expected
    tree = ast.parse(Path(checkpoint_compat.__file__).read_text(encoding='utf-8'))
    assignments = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == 'CHECKPOINT_UPGRADES' for target in node.targets)
    ]
    assert len(assignments) == 1
    assert isinstance(assignments[0].value, ast.Dict)
    keys = [key.value for key in assignments[0].value.keys]
    assert len(keys) == len(set(keys)) == len(expected)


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
