"""A code change that alters what a stage stores, without touching its prompt or schema, must bump the
stage's version, or saved checkpoints would be reused silently. See tests/helpers/stage_pins.py."""

import json

from helpers import stage_pins


def test_stage_code_matches_its_pins_and_version():
    pinned = json.loads(stage_pins.PINS.read_text(encoding='utf-8'))
    assert stage_pins.problems(pinned, stage_pins.current()) == []


def test_a_code_change_without_a_version_bump_is_caught(monkeypatch):
    pinned = stage_pins.current()
    real = stage_pins.code_hash
    monkeypatch.setattr(
        stage_pins, 'code_hash', lambda target: 'changed' if target == 'contracts/normalize.py' else real(target)
    )
    [message] = stage_pins.problems(pinned, stage_pins.current())
    assert message.startswith('region_extraction: contracts/normalize.py changed but its version is still')


def test_a_bumped_version_asks_to_refresh_the_pins(monkeypatch):
    pinned = stage_pins.current()
    real = stage_pins.versions
    step = 'dspy_steps.ExtractPieceSpacing'
    monkeypatch.setattr(stage_pins, 'versions', lambda: dict(real(), **{step: real()[step] + 1}))
    [message] = stage_pins.problems(pinned, stage_pins.current())
    assert message.startswith(step + ': version is now')


def test_comments_docstrings_and_layout_do_not_count(tmp_path, monkeypatch):
    source = 'def f(x):\n    """Doc."""\n    return x + 1\n'
    edited = '# a comment\ndef f(x):\n    """Other doc."""\n\n    return  x+1  # why\n'
    changed = 'def f(x):\n    return x + 2\n'
    hashes = []
    for i, text in enumerate((source, edited, changed)):
        (tmp_path / f'm{i}.py').write_text(text, encoding='utf-8')
    monkeypatch.setattr(stage_pins, 'PACKAGE', tmp_path)
    hashes = [stage_pins.code_hash(f'm{i}.py:f') for i in range(3)]
    assert hashes[0] == hashes[1] != hashes[2]


def test_update_refuses_changed_code_with_the_same_version(tmp_path, monkeypatch):
    monkeypatch.setattr(stage_pins, 'PINS', tmp_path / 'pins.json')
    stage_pins.update()
    real = stage_pins.code_hash
    monkeypatch.setattr(
        stage_pins, 'code_hash', lambda target: 'changed' if target == 'knowledge/rules.py' else real(target)
    )
    assert stage_pins.update() == ['region_extraction', 'relationship_verification']
    assert stage_pins.update(['region_extraction', 'relationship_verification']) == []
    assert stage_pins.problems(json.loads((tmp_path / 'pins.json').read_text()), stage_pins.current()) == []


def test_the_output_shaping_code_named_in_203_is_pinned():
    """#203 names dspy_steps.py, normalize.py, rules.py and prepare_images; the fixing trace shapes the
    region result too when --trace-fixing-paths is on."""
    pinned = {target for targets in stage_pins.STAGE_CODE.values() for target in targets}
    assert {
        'contracts/normalize.py',
        'knowledge/rules.py',
        'document/source.py:prepare_images',
        'extraction/fixing_trace.py:trace_empty_paths',
    } <= pinned
    for step in ('ClassifyDrawing', 'ClassifyFWR', 'ExtractPieceSpacing', 'ClassifyRelation'):
        assert any(t.startswith('extraction/dspy_steps.py:') for t in stage_pins.STAGE_CODE['dspy_steps.' + step])


def test_a_dspy_reward_change_asks_only_its_own_step_for_a_bump(monkeypatch):
    """Each dspy step has its own version, so changing one reward re-reads only that step's saved answers."""
    pinned = stage_pins.current()
    real = stage_pins.code_hash
    target = 'extraction/dspy_steps.py:relation_reward'
    monkeypatch.setattr(stage_pins, 'code_hash', lambda t: 'changed' if t == target else real(t))
    [message] = stage_pins.problems(pinned, stage_pins.current())
    assert message.startswith('dspy_steps.ClassifyRelation: ' + target)


def test_step_contracts_carry_their_own_step_version():
    from facade_dspy.extraction import dspy_steps

    backend = type('Backend', (), {'model': 'm'})()
    versions = {sig.__name__: dspy_steps.step_contract(sig, backend)['version'] for sig in dspy_steps.OUTPUTS}
    assert versions == dspy_steps.STEP_VERSIONS


def test_applying_a_saved_dspy_answer_is_not_pinned():
    """complete, _evidence and _mark apply an accepted answer on every run; nothing they produce is saved."""
    pinned = {target for targets in stage_pins.STAGE_CODE.values() for target in targets}
    assert not {f'extraction/dspy_steps.py:{name}' for name in ('complete', '_evidence', '_mark')} & pinned


def _edited_package(tmp_path, monkeypatch, path, old, new):
    """A copy of the package with one edit; the pins of the copy against the real pins."""
    import shutil

    copy = tmp_path / 'facade_dspy'
    shutil.copytree(stage_pins.PACKAGE, copy, ignore=shutil.ignore_patterns('__pycache__'))
    text = (copy / path).read_text(encoding='utf-8')
    assert text.count(old) == 1, old
    (copy / path).write_text(text.replace(old, new), encoding='utf-8')
    pinned = stage_pins.current()
    monkeypatch.setattr(stage_pins, 'PACKAGE', copy)
    monkeypatch.setattr(stage_pins, '_MODULES', {})
    return {message.split(':')[0] for message in stage_pins.problems(pinned, stage_pins.current())}


def test_a_helper_or_constant_a_pinned_function_uses_is_pinned_too(tmp_path, monkeypatch):
    """#203: the image the model reads changes with FOCUS_PIXELS or content_box, which prepare_images uses."""
    assert 'region_extraction' in _edited_package(
        tmp_path, monkeypatch, 'document/source.py', 'FOCUS_PIXELS = 3200', 'FOCUS_PIXELS = 1000'
    )


def test_a_helper_function_change_is_caught(tmp_path, monkeypatch):
    stages = _edited_package(
        tmp_path, monkeypatch, 'document/source.py', 'def content_box(page):', 'def content_box(page, extra=None):'
    )
    assert 'region_extraction' in stages


def test_what_a_backend_sends_is_pinned_against_its_request_version(tmp_path, monkeypatch):
    """#203: MAX_OUTPUT and the image detail change what the model receives (BACKEND_REQUEST_VERSIONS)."""
    assert _edited_package(
        tmp_path, monkeypatch, 'backends/anthropic_api.py', "'extraction': 32000", "'extraction': 16000"
    ) == {'backend.anthropic'}
    monkeypatch.undo()
    assert _edited_package(
        tmp_path / 'b', monkeypatch, 'backends/openai_api.py', "'detail': 'high'", "'detail': 'low'"
    ) == {'backend.openai'}
