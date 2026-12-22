"""Credential guard checks never open the real environment file."""

import os
import dotenv
import dotenv.main
import pytest
from cwc_catalogue.extraction import agent as program
import re
from pathlib import Path
from cwc_catalogue.extraction import agent
from cwc_catalogue.contracts import prompts
from socket import gaierror
from urllib.error import URLError
from cwc_catalogue.cli import page_numbers
from cwc_catalogue.backends.openai_api import OpenAIResponses

def test_real_dotenv_is_blocked_through_all_loaders(tmp_path, monkeypatch):
    # Point the guard at a .env that exists, so find_dotenv returns it on every machine.
    import conftest

    path = tmp_path / '.env'
    path.write_text('OPENAI_API_KEY=offline-guard-fixture\n')
    monkeypatch.setattr(conftest, 'REAL_ENV', path.resolve())
    monkeypatch.delenv('PYTHON_DOTENV_DISABLED', raising=False)
    monkeypatch.chdir(tmp_path)
    for loader in (
        dotenv.load_dotenv,
        dotenv.dotenv_values,
        program.load_dotenv,
        lambda path: dotenv.main.DotEnv(path).dict(),
    ):
        with pytest.raises(AssertionError, match='repository .env'):
            loader(path)
    with pytest.raises(AssertionError, match='repository .env'):
        dotenv.find_dotenv('.env', usecwd=True)
    assert 'OPENAI_API_KEY' not in os.environ

def test_temporary_dotenv_allowed(tmp_path, monkeypatch):
    monkeypatch.delenv('PYTHON_DOTENV_DISABLED', raising=False)
    path = tmp_path / '.env'
    path.write_text('OPENAI_API_KEY=offline-guard-fixture\n')
    assert dotenv.load_dotenv(path)
    assert os.environ['OPENAI_API_KEY'] == 'offline-guard-fixture'

def test_api_credentials_are_absent_at_test_start():
    assert 'OPENAI_API_KEY' not in os.environ
    assert 'ANTHROPIC_API_KEY' not in os.environ

# test_generic_guard.py

def test_production_code_and_prompts_exclude_catalogue_examples():
    package = Path(agent.__file__).resolve().parents[1]
    # catalogues, makers and series the project was tried on: never in code, comments, prompts or knowledge
    catalogue_tokens = re.compile(
        r'LA02|TECHNAL|ALUPCO|Géode|Geode|32374|50SG|235\s?918|235456|\b14\.5\b'
        r'|\bFWS\s?\d|Sch[uü]co|\bMX[ _]?(?:Toggle|conc)|Alumil|Bustan',
        re.IGNORECASE,
    )
    for pattern in ('*.py', '*.md', '*.json'):
        for path in package.rglob(pattern):
            assert not catalogue_tokens.search(path.read_text(encoding='utf-8')), path
    # nor in the documentation others read first
    for path in [package.parent / 'README.md', *(package.parent / 'docs').rglob('*.md')]:
        assert not catalogue_tokens.search(path.read_text(encoding='utf-8')), path
    for name in (
        'READING_RULES',
        'REVIEW_RULES',
        'RELATION_RULES',
        'IDENTITY_RULES',
        'PIECE_LAYOUT_RULES',
        'SCAN_RULES',
    ):
        prompt = getattr(agent, name)
        assert not catalogue_tokens.search(prompt), name
        assert not re.search(r'\b(?:page\s+\d+|(?:100|130|150|180)\s*mm)\b', prompt, re.I), name
        assert not re.search(r'\b(?:d/2|n\.d)\b', prompts._READING_RULES_TEMPLATE), name

# test_standalone.py

def test_page_ranges_preserve_requested_order_and_remove_duplicates():
    assert page_numbers('12,10-13,12') == [12, 10, 11, 13]

def test_responses_retries_dns_but_does_not_repeat_ambiguous_generation(monkeypatch):
    backend = OpenAIResponses.__new__(OpenAIResponses)
    backend.key = 'offline-test'
    calls = []

    def send_after_dns_failure(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise URLError(gaierror('DNS lookup failed'))
        return {'status': 'completed'}

    monkeypatch.setattr('cwc_catalogue.backends.http.sleep', lambda delay: None)
    monkeypatch.setattr(backend, '_send', send_after_dns_failure)
    assert backend.request('', {}) == {'status': 'completed'}
    assert len(calls) == 2

    def ambiguous_failure(request, timeout):
        calls.append(request.full_url)
        raise URLError(TimeoutError('Response timed out'))

    monkeypatch.setattr(backend, '_send', ambiguous_failure)
    with pytest.raises(URLError):
        backend.request('', {})
    assert len(calls) == 3
