"""The saved runs of the golden tests and the catalogue PDF each needs.

The ALUPCO and MX Toggle PDFs are not in the repository (size, copyright): their tests are skipped without
them, and fail instead with FACADE_REQUIRE_GOLDEN=1, so a machine that has them never passes in silence."""

import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / 'tests' / 'golden'
CATALOGUES = {k: v for k, v in json.loads((GOLDEN / 'catalogues.json').read_text('utf-8')).items() if k != '_'}
DELIVERABLES = ('article_db', 'assembly_db', 'questions', 'references')

def pdf(name):
    path = ROOT / CATALOGUES[name]['pdf']
    if not path.exists():
        message = f'{path.relative_to(ROOT)} is not in the repository; put the catalogue there to check {name}'
        if os.environ.get('FACADE_REQUIRE_GOLDEN') == '1':
            pytest.fail(message)
        pytest.skip(message)
    return path

def expected(name, deliverable):
    return (GOLDEN / name / 'expected' / f'{deliverable}.json').read_bytes()
