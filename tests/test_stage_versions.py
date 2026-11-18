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
    monkeypatch.setattr(stage_pins, 'versions', lambda: dict(real(), dspy_steps=real()['dspy_steps'] + 1))
    [message] = stage_pins.problems(pinned, stage_pins.current())
    assert message.startswith('dspy_steps: version is now')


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
    assert any(target.startswith('extraction/dspy_steps.py:') for target in stage_pins.STAGE_CODE['dspy_steps'])
