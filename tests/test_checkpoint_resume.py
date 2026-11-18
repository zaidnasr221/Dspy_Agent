from hashlib import sha256
from pathlib import Path
from facade_dspy.core import checkpoint_compat
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.core.storage import read
import pytest
from facade_dspy.core.storage import dump
from helpers.checkpoints import contracts_unchanged_since_legacy, legacy_run
from helpers.pipeline import FakeBackend, pdf_file


def test_mixed_line_endings_are_equivalent_but_changed_code_is_not(tmp_path, monkeypatch):
    raw = b'first\r\nsecond\nthird\r\n'
    (tmp_path / 'knowledge').mkdir()
    (tmp_path / 'knowledge' / 'rules.py').write_bytes(raw)
    from facade_dspy.core import code_refs

    monkeypatch.setattr(code_refs, 'PACKAGE_ROOT', tmp_path)
    digest = lambda b: sha256(b).hexdigest()
    assert checkpoint_compat.compatible_code('code:rules.py', digest(raw.replace(b'\r\n', b'\n')), digest(raw))
    assert not checkpoint_compat.compatible_code('code:rules.py', digest(b'changed'), digest(raw))


@pytest.mark.parametrize('ref', ['code:budget.py', 'code:model.py'])
def test_real_code_accepts_equivalent_line_endings_both_ways(ref):
    from facade_dspy.core import code_refs

    code = code_refs.code_path(ref).read_bytes().replace(b'\r\n', b'\n')
    lf, crlf = (sha256(value).hexdigest() for value in (code, code.replace(b'\n', b'\r\n')))
    assert checkpoint_compat.compatible_code(ref, lf, crlf)
    assert checkpoint_compat.compatible_code(ref, crlf, lf)
    assert not checkpoint_compat.compatible_code(ref, '0' * 64, crlf)


def test_extraction_checkpoints_depend_on_the_reading_contract_and_resume_makes_no_calls(tmp_path):
    calls = []
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)

    def run():
        return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
            pdf_url=pdf.as_uri()
        )

    first = run()
    before = list(calls)
    queue = read(Path(first.output_directory) / 'work/queue.json')
    import json

    specs = [json.loads(j['spec']) for j in queue['jobs'] if j['stage'] == 'region_extraction']
    assert specs and all('run:contracts/region_extraction.json' in spec['inputs'] for spec in specs)
    run()
    assert calls == before


def test_mock_requires_explicit_source_and_pages(tmp_path):
    import subprocess
    import sys
    import os

    env = dict(os.environ, FACADE_MOCK_OUT=str(tmp_path / 'mock'))
    env.pop('FACADE_MOCK_PDF', None)
    result = subprocess.run(
        [sys.executable, 'evaluation/mock_alupco_pipeline.py', '--help'], env=env, capture_output=True, text=True
    )
    assert result.returncode == 0 and '--pdf' in result.stdout and '--pages' in result.stdout


def _without_typed_adapter(run, spec):
    spec['inputs'].pop('code:dspy_steps.py')


def _profile_era(run, spec):
    """Region jobs committed while manufacturer profiles existed listed manufacturers.py and the pin file."""
    dump(run / 'manufacturer_profile.json', {'version': 1, 'retired': True})
    spec['inputs'].pop('code:rules.py')
    spec['inputs'].update({'code:manufacturers.py': '0' * 64, 'run:manufacturer_profile.json': '1' * 64})


def _first_run(tmp_path):
    calls = []
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)

    def run():
        return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
            pdf_url=pdf.as_uri()
        )

    return Path(run().output_directory), run, calls


@pytest.mark.parametrize('change', [_without_typed_adapter, _profile_era], ids=['before-typed-adapter', 'profile-era'])
def test_historical_checkpoints_resume_without_calls(tmp_path, monkeypatch, change):
    run_path, run, calls = _first_run(tmp_path)
    contracts_unchanged_since_legacy(monkeypatch, run_path)
    legacy_run(
        run_path / 'work',
        lambda spec: change(run_path, spec) if spec['stage'] == 'region_extraction' else None,
        audit=True,
    )
    before = list(calls)
    resumed = run()
    assert calls == before
    assert resumed.coverage['complete_proposal_pages'] == [1, 2]


@pytest.mark.parametrize('listed', [True, False], ids=['listed-old-hash', 'unlisted-old-hash'])
def test_old_code_hash_is_reused_only_when_listed_in_checkpoint_upgrades(tmp_path, monkeypatch, listed):
    """Behaviour of CHECKPOINT_UPGRADES: a checkpoint made by an older rules.py is reused only when that
    old hash is listed as upgradeable to the last pre-contract one; otherwise its reading is not trusted."""
    run_path, run, calls = _first_run(tmp_path)
    contracts_unchanged_since_legacy(monkeypatch, run_path)
    old, current = 'a' * 64, {}

    def change(spec):
        if 'code:rules.py' in spec['inputs']:
            current['sha'] = spec['inputs']['code:rules.py']
            spec['inputs']['code:rules.py'] = old

    legacy_run(run_path / 'work', change)
    if listed:
        monkeypatch.setitem(checkpoint_compat.CHECKPOINT_UPGRADES, 'code:rules.py', ((old,), (current['sha'],)))
    before = list(calls)
    if listed:
        assert run().coverage['complete_proposal_pages'] == [1, 2]
    else:  # refused before any model call: the run is kept for inspection, nothing is re-read silently
        with pytest.raises(ValueError, match=r'older than the last version they can migrate from \(rules.py\)'):
            run()
    assert calls == before
