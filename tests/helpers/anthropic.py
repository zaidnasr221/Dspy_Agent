"""An Anthropic backend with a faked request, for backend tests."""

from cwc_catalogue.backends.anthropic_api import AnthropicMessages
from cwc_catalogue.backends.budget import Budget

def reply(text='{"ok": true}', stop='end_turn', usage=None):
    return {
        'content': [{'type': 'text', 'text': text}],
        'stop_reason': stop,
        'usage': usage
        or {'input_tokens': 1000, 'output_tokens': 200, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0},
    }

def backend(tmp_path, monkeypatch, sent, answer=None, model='claude-sonnet-5-5', count=1000):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    api = AnthropicMessages(tmp_path, Budget(tmp_path, 5, 0.5), model)

    def request(endpoint, payload):
        sent.append((endpoint, payload))
        return {'input_tokens': count} if endpoint == '/count_tokens' else (answer or reply())

    monkeypatch.setattr(api, 'request', request)
    folder = tmp_path / 'inputs'
    folder.mkdir(exist_ok=True)
    (folder / 'source.png').write_bytes(b'png-1')
    (folder / 'focus.png').write_bytes(b'png-2')
    (folder / 'scope.json').write_text('{"unit": 1}', encoding='utf-8')
    return api, folder
