"""Golden master (#216): replaying a saved run (no model call) gives the same five deliverables.

Every simplification must keep these identical. After a change that is meant to alter the outputs, refresh
them with FACADE_GOLDEN_UPDATE=1 and review the diff of tests/golden/*/expected in the same commit.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / 'tests' / 'golden'
CATALOGUES = {k: v for k, v in json.loads((GOLDEN / 'catalogues.json').read_text('utf-8')).items() if k != '_'}
DELIVERABLES = ('article_db', 'article_table', 'assembly_db', 'review', 'questions')


@pytest.mark.parametrize('name', sorted(CATALOGUES))
def test_replay_gives_the_same_deliverables(name, tmp_path):
    pdf = ROOT / CATALOGUES[name]['pdf']
    if not pdf.exists():
        pytest.skip(f'{pdf.relative_to(ROOT)} is not in the repository; put the catalogue there to check {name}')
    reuse = tmp_path / 'reuse'
    shutil.copytree(GOLDEN / name / 'run', reuse)  # the saved run is never written to
    [run] = reuse.iterdir()
    out = tmp_path / 'out'
    command = [sys.executable, '-m', 'facade_dspy', str(pdf), '--replay', '--reuse', str(run)]
    command += ['--budget-usd', '0', '--out', str(out)]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    assert done.returncode == 0, done.stderr[-3000:]
    [data] = out.glob('*/data')
    expected = GOLDEN / name / 'expected'
    for deliverable in DELIVERABLES:
        produced = (data / f'{deliverable}.json').read_bytes()
        if os.environ.get('FACADE_GOLDEN_UPDATE') == '1':
            (expected / f'{deliverable}.json').write_bytes(produced.replace(b'\r\n', b'\n'))
            continue
        # Byte for byte, except the line ending each platform writes (CRLF on Windows).
        assert produced.replace(b'\r\n', b'\n') == (expected / f'{deliverable}.json').read_bytes(), (
            f'{name}: {deliverable}.json changed'
        )
