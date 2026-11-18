"""A run folder really written by the last code before reading contracts (99083d7^ = 173a35b), not one
rebuilt from today's files (#202).

tests/fixtures/run_written_by_99083d7_parent.zip was made by running the 99083d7^ tree itself
(`git archive 99083d7^`) with the fake backend of that tree (tests/helpers/pipeline.FakeBackend, no model
call) on its two-page fixture PDF, with --out /tmp/legacy_fixture/runs."""

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from facade_dspy.core.code_refs import code_path
from facade_dspy.core.legacy_checkpoints import LAST_SOURCE_HASHES
from facade_dspy.core.queue import digest, legacy_code_problems, legacy_spec
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend

FIXTURE = Path(__file__).parent / 'fixtures' / 'run_written_by_99083d7_parent.zip'


@pytest.fixture
def legacy(tmp_path):
    with zipfile.ZipFile(FIXTURE) as archive:
        archive.extractall(tmp_path)
    return tmp_path


def specs(folder):
    [database] = (folder / 'runs').glob('*/work/queue.sqlite')
    with sqlite3.connect(database) as connection:
        return [json.loads(spec) for (spec,) in connection.execute('SELECT spec FROM jobs')]


def test_its_recorded_source_hashes_are_the_frozen_last_versions(legacy):
    found = specs(legacy)
    assert len(found) == 9 and all(legacy_spec(spec) for spec in found)
    # Every source file the real run recorded is accepted by the frozen 99083d7^ layer ...
    assert [legacy_code_problems(spec) for spec in found] == [[]] * len(found)
    # ... while today's files differ, so a check against them (the bug in #202) refuses the run.
    recorded = {ref: sha for spec in found for ref, sha in spec['inputs'].items() if ref.startswith('code:')}
    recorded['code:queue.py'] = found[0]['worker_code_sha256']
    changed = sorted(ref for ref, sha in recorded.items() if digest(code_path(ref)) != sha)
    assert {'code:program.py', 'code:queue.py', 'code:source.py'} <= set(changed)
    # LF (as recorded here, and as git stores them) and CRLF (a Windows checkout) are both frozen.
    assert all(len(LAST_SOURCE_HASHES[ref]) == 2 and sha in LAST_SOURCE_HASHES[ref] for ref, sha in recorded.items())


def test_resuming_it_is_refused_with_the_reason_before_any_model_call(legacy):
    """Its index was written by 173a35b with the broader drawing patterns that #186 reverted, so it is
    refused with that reason; nothing is read again and nothing is paid."""
    calls = []
    with pytest.raises(ValueError, match='earlier catalogue_conventions.json patterns; create a new workspace'):
        FacadeExtractionAgent(out=legacy / 'runs', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
            pdf_url=(legacy / 'fixture.pdf').as_uri()
        )
    assert calls == []
