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



def test_compat_table_preserves_all_hashes():
    import json
    from facade_dspy.core import checkpoint_compat
    frozen = json.loads((Path(__file__).parent / 'fixtures' / 'checkpoint_compat_frozen.json').read_text(encoding='utf-8'))
    expected = {ref: tuple(tuple(hashes) for hashes in pair) for ref, pair in frozen.items()}
    from hashlib import sha256
    fixtures = Path(__file__).parent / 'fixtures'
    layers = [
        json.loads((fixtures / name).read_text(encoding='utf-8'))
        for name in ('checkpoint_relocation_hashes.json', 'checkpoint_flat_layout_hashes.json')
    ]
    newest = {ref: index for index, layer in enumerate(layers) for ref in layer}
    changed_extraction_inputs = {'code:program.py', 'code:rules.py', 'code:schema.py', 'code:dspy_steps.py',
                                 'code:knowledge/field_aliases.json', 'code:queue.py',
                                 'code:fixing_trace.py', 'code:claude_tool.py', 'code:opencode_tool.py'}
    for index, layer in enumerate(layers):
        for ref, hashes in layer.items():
            old, accepted = expected[ref]
            if newest[ref] == index:
                raw = code_refs.code_path(ref).read_bytes()
                lf = raw.replace(b'\r\n', b'\n')
                actual = {sha256(value).hexdigest() for value in (raw, lf, lf.replace(b'\n', b'\r\n'))}
                if ref in changed_extraction_inputs:
                    assert actual.isdisjoint(old + accepted + tuple(hashes))
                else:
                    # Check both line endings because core.autocrlf can change the checkout.
                    assert actual - set(old + accepted) <= set(hashes)
                    assert sha256(lf).hexdigest() in set(old + accepted + tuple(hashes))
                    if index == len(layers) - 1:
                        assert actual - set(old + accepted) == set(hashes)
            expected[ref] = (old, accepted + tuple(hashes))
    assert checkpoint_compat.CHECKPOINT_UPGRADES == expected
    tree = ast.parse(Path(checkpoint_compat.__file__).read_text(encoding='utf-8'))
    assignments = [node for node in tree.body if isinstance(node, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == 'CHECKPOINT_UPGRADES' for target in node.targets)]
    assert len(assignments) == 1
    assert isinstance(assignments[0].value, ast.Dict)
    keys = [key.value for key in assignments[0].value.keys]
    assert len(keys) == len(set(keys)) == len(expected)



def test_extraction_keeps_legacy_code_reference_set(tmp_path):
    import json
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from facade_dspy.core.storage import read
    from helpers.pipeline import FakeBackend, pdf_file
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1,
                                  backend_factory=lambda *_: FakeBackend([]))(pdf_url=pdf.as_uri())
    jobs = read(Path(result.output_directory) / 'work' / 'queue.json')['jobs']
    specs = [json.loads(job['spec']) for job in jobs if job['stage'] == 'region_extraction']
    expected = {'code:program.py', 'code:dspy_steps.py', 'code:schema.py', 'code:normalize.py',
                'code:source.py', 'code:claude_tool.py', 'code:opencode_tool.py', 'code:model.py',
                'code:tool_protocol.py', 'code:budget.py', 'code:importer.py', 'code:rules.py',
                'code:knowledge/system_profiles.json', 'code:knowledge/catalogue_conventions.json',
                'code:knowledge/classes.json', 'code:knowledge/spacing_notation.json', 'code:knowledge/numbers.py'}
    expected |= {'code:openai_api.py'}  # the default backend (openai) adds its own transport
    assert specs
    for spec in specs:
        assert {ref for ref in spec['inputs'] if ref.startswith('code:')} == expected
