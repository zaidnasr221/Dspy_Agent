"""Prevent tests from loading repository credentials, including imported aliases."""

from contextlib import contextmanager
from pathlib import Path
import os
import pytest
import dotenv
import dotenv.main

REAL_ENV = (Path(__file__).resolve().parents[1] / '.env').resolve()
_GUARD = None


def _check_path(path):
    if path and Path(path).resolve() == REAL_ENV:
        raise AssertionError('Tests must not load the repository .env')


def _install_guard():
    global _GUARD
    if _GUARD is not None:
        return
    _GUARD = pytest.MonkeyPatch()
    original_load = dotenv.main.load_dotenv
    original_values = dotenv.main.dotenv_values
    original_find = dotenv.main.find_dotenv
    original_stream = dotenv.main.DotEnv._get_stream

    def guarded_find(*args, **kwargs):
        path = original_find(*args, **kwargs)
        _check_path(path)
        return path

    def guarded_load(dotenv_path=None, stream=None, **kwargs):
        # Disabled loading performs no path lookup and no I/O, as in python-dotenv.
        if os.environ.get('PYTHON_DOTENV_DISABLED', '').lower() in ('1', 'true', 't', 'yes', 'y'):
            return False
        path = guarded_find() if dotenv_path is None and stream is None else dotenv_path
        _check_path(path)
        return original_load(path, stream=stream, **kwargs)

    def guarded_values(dotenv_path=None, stream=None, **kwargs):
        path = guarded_find() if dotenv_path is None and stream is None else dotenv_path
        _check_path(path)
        return original_values(path, stream=stream, **kwargs)

    @contextmanager
    def guarded_stream(instance):
        _check_path(instance.dotenv_path)
        with original_stream(instance) as stream:
            yield stream

    for module in (dotenv, dotenv.main):
        _GUARD.setattr(module, 'load_dotenv', guarded_load)
        _GUARD.setattr(module, 'dotenv_values', guarded_values)
        _GUARD.setattr(module, 'find_dotenv', guarded_find)
    _GUARD.setattr(dotenv.main.DotEnv, '_get_stream', guarded_stream)


def pytest_configure(config):
    # Install before collection imports package-level dotenv aliases.
    _install_guard()
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    # The intermediate datasets are what many tests check; a normal run does not write them.
    os.environ['FACADE_INTERMEDIATE_FILES'] = '1'
    for name in ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY'):
        os.environ.pop(name, None)


@pytest.fixture(scope='session', autouse=True)
def repository_dotenv_guard():
    _install_guard()
    yield


@pytest.fixture(autouse=True)
def isolated_api_keys(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    monkeypatch.setenv('PYTHON_DOTENV_DISABLED', '1')
