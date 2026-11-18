"""The project runs on Python 3.14, like the rest of CWC (#169): the declared requirement, the pinned
version file and the interpreter running the tests all agree, so an older Python fails here first."""

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_project_requires_python_314():
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    assert project['requires-python'] == '>=3.14'
    assert (ROOT / '.python-version').read_text(encoding='utf-8').strip() == '3.14'
    assert 'py -3.14 -m venv .venv' in (ROOT / 'README.md').read_text(encoding='utf-8')


def test_tests_run_on_python_314():
    assert sys.version_info >= (3, 14), f'Python {sys.version.split()[0]}: create .venv with py -3.14'
