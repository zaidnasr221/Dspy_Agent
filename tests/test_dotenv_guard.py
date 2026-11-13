"""Credential guard checks never open the real environment file."""
import os
from pathlib import Path
import dotenv
import dotenv.main
import pytest
from facade_dspy.pipeline import agent as program


def test_real_dotenv_is_blocked_through_all_loaders(monkeypatch):
    monkeypatch.delenv('PYTHON_DOTENV_DISABLED', raising=False)
    path = Path(__file__).resolve().parents[1] / '.env'
    for loader in (dotenv.load_dotenv, dotenv.dotenv_values, program.load_dotenv,
                   lambda path: dotenv.main.DotEnv(path).dict()):
        with pytest.raises(AssertionError, match='repository .env'):
            loader(path)
    with pytest.raises(AssertionError, match='repository .env'):
        dotenv.find_dotenv(str(path), usecwd=True)


def test_temporary_dotenv_allowed(tmp_path, monkeypatch):
    monkeypatch.delenv('PYTHON_DOTENV_DISABLED', raising=False)
    path = tmp_path / '.env'
    path.write_text('OPENAI_API_KEY=offline-guard-fixture\n')
    assert dotenv.load_dotenv(path)
    assert os.environ['OPENAI_API_KEY'] == 'offline-guard-fixture'


def test_api_credentials_are_absent_at_test_start():
    assert 'OPENAI_API_KEY' not in os.environ
    assert 'ANTHROPIC_API_KEY' not in os.environ
