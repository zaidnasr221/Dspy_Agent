"""Anthropic Messages API vision backend for bounded catalogue extraction (no CLI, no subprocess).

Same contract as the direct OpenAI backend: the images go in one call, the input tokens are counted
first, the exact cost is reserved from knowledge/model_prices.json with max_tokens as the output cap,
and the cost is settled from the reply's usage. A paid reply is saved and replayed at no cost when the
exact same request is made again.
"""

import base64
import json
import os
from socket import gaierror
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from facade_dspy.backends.model import model_prices, prices_for_prompt
from facade_dspy.core.storage import dump, filehash, objecthash, read
from facade_dspy.core.tool_protocol import (
    AuthenticationFailure,
    FRESH_READ,
    IncompleteRead,
    InsufficientCredits,
    MalformedReply,
    ModelRefusal,
    ProviderRejected,
    RateLimitFailure,
    ToolFailure,
    redact,
)

API = 'https://api.anthropic.com/v1/messages'
VERSION = '2023-06-01'
# Claude 5.5 models think by default and thinking counts against max_tokens, so the caps leave room for it;
# the reservation uses the cap, the cost settles from the reply's usage.
MAX_OUTPUT = {'identity': 8000, 'extraction': 32000, 'relation_check': 16000, 'review': 16000, 'coverage_check': 8000}
EFFORT = 'low'  # output_config.effort: keeps thinking short; the reading is guided by the prompt


class AnthropicMessages:
    def __init__(self, run, budget, model):
        self.run, self.budget, self.model = run, budget, model
        self.prices = model_prices('anthropic', model)  # refuses a model without prices
        self.key = os.environ.get('ANTHROPIC_API_KEY', '').strip()
        if not self.key:
            raise AuthenticationFailure('Set ANTHROPIC_API_KEY for the Anthropic backend')

    def request(self, endpoint, payload):
        # Replies are not streamed, so the wait grows with the output cap: 32000 tokens at ~40 tokens/s plus
        # time to read the images. Counting tokens is quick.
        timeout = 60 if endpoint == '/count_tokens' else max(300, 120 + payload.get('max_tokens', 0) // 40)
        req = Request(
            API + endpoint,
            json.dumps(payload).encode(),
            {'x-api-key': self.key, 'anthropic-version': VERSION, 'content-type': 'application/json'},
        )
        for delay in (2, 4, 8, 16, None):
            try:
                return self._send(req, timeout)
            except URLError as error:
                safe_to_retry = isinstance(error.reason, gaierror) or (
                    endpoint == '/count_tokens' and 'EOF occurred' in str(error.reason)
                )
                if delay is None or not safe_to_retry:
                    raise
                sleep(delay)

    @staticmethod
    def _send(req, timeout=300):
        try:
            with urlopen(req, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as error:
            message = redact(error.read().decode(errors='replace')[:2000])
            if error.code in (401, 403):
                raise AuthenticationFailure('Anthropic authentication or access rejected: ' + message) from None
            if 'credit balance' in message.lower() or error.code == 402:
                raise InsufficientCredits('Anthropic credits rejected the request: ' + message) from None
            if error.code in (429, 529):
                raise RateLimitFailure(f'Anthropic rate limit or overload ({error.code}): ' + message) from None
            raise ProviderRejected(f'Anthropic HTTP {error.code}: {message}') from None

    # --- saved replies -------------------------------------------------------------------------

    def _cache_path(self, request_hash):
        return self.run / 'tool_cache' / f'anthropic-{request_hash}.json'

    def _reply(self, raw, cost, cache_hit):
        response = read(raw)
        if response.get('stop_reason') == 'max_tokens':
            raise IncompleteRead(f'Anthropic reply stopped at max_tokens ({response.get("usage")})')
        if response.get('stop_reason') == 'refusal':
            raise ModelRefusal(f'Anthropic model declined to answer; raw response retained: {raw.name}')
        text = ''.join(block.get('text', '') for block in response.get('content', []) if block.get('type') == 'text')
        output = parse_json(text)
        if output is None:
            raise MalformedReply('Anthropic completed without one JSON object')
        return dict(
            output=output,
            raw_response=raw.relative_to(self.run).as_posix(),
            usage=response.get('usage'),
            reported_cost_usd=cost,
            cache_hit=cache_hit,
            backend='anthropic',
            model=self.model,
        )

    def saved_reply(self, request_hash):
        """A complete reply already paid for this exact request (same prompt, images, model, cap)."""
        index = self._cache_path(request_hash)
        if not index.exists():
            return None
        saved = read(index)
        raw = self.run / saved['raw_response']
        if saved.get('request_hash') != request_hash or not raw.exists() or filehash(raw) != saved.get('raw_sha256'):
            raise ToolFailure('Saved Anthropic reply changed; no request sent')
        try:
            return self._reply(raw, 0, True)
        except ModelRefusal:
            raise  # the same request would be declined again: replay the refusal, use --fresh-read to pay again
        except (IncompleteRead, ToolFailure):
            return None  # nothing usable to replay: the next request is paid

    # --- one call ------------------------------------------------------------------------------

    def execute(self, task, prompt, schema, folder, heartbeat):
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix in {'.png', '.json', '.txt'})
        content = [
            {
                'type': 'text',
                'text': prompt + '\nReturn only one JSON object matching this schema, with no '
                'other text: ' + json.dumps(schema, ensure_ascii=False),
            }
        ]
        for path in files:
            content.append({'type': 'text', 'text': path.name})
            if path.suffix == '.png':
                content.append(
                    {
                        'type': 'image',
                        'source': {
                            'type': 'base64',
                            'media_type': 'image/png',
                            'data': base64.b64encode(path.read_bytes()).decode(),
                        },
                    }
                )
            else:
                content[-1]['text'] += '\n' + path.read_text(encoding='utf-8')
        base = dict(model=self.model, messages=[dict(role='user', content=content)])
        maximum = MAX_OUTPUT[task]
        settings = dict(max_tokens=maximum, output_config={'effort': EFFORT})
        request_hash = objecthash(dict(base, **settings))
        saved = None if FRESH_READ.get() else self.saved_reply(request_hash)
        if saved is not None:
            return saved
        heartbeat()
        count = self.request('/count_tokens', base)['input_tokens']
        limit = self.prices.get('max_standard_input_tokens')
        if limit and count > limit:
            raise ToolFailure('Anthropic input exceeds the model input limit')
        price = prices_for_prompt(self.prices, count)
        # Bound input at the uncached rate and output at the enforced max_tokens.
        reserve = (count * price['input_per_million'] + maximum * price['output_per_million']) / 1_000_000
        attempt = self.budget.reserve(
            request_hash,
            dict(backend='Anthropic Messages', model=self.model, input_tokens=count, max_output_tokens=maximum),
            amount=reserve,
        )
        try:
            response = self.request('', dict(base, **settings))
        except (AuthenticationFailure, InsufficientCredits, RateLimitFailure, ProviderRejected):
            # The provider answered with an error status: nothing was generated, so nothing stays reserved.
            self.budget.release_unused(attempt, 'Anthropic rejected the request before generation')
            raise
        except URLError as error:
            # Not connected: nothing was sent. A timeout or a reset after sending keeps the reservation,
            # because the model may have run and been billed.
            if isinstance(error.reason, (gaierror, ConnectionRefusedError)):
                self.budget.release_unused(attempt, 'Could not connect to Anthropic; nothing was sent')
            else:
                self.budget.mark_sent_without_reply(
                    attempt, 'Anthropic request sent, no reply: ' + str(error.reason)[:200]
                )
            raise
        except OSError as error:  # a read timeout or reset while waiting for the reply
            self.budget.mark_sent_without_reply(attempt, 'Anthropic request sent, no reply: ' + str(error)[:200])
            raise
        except BaseException as error:
            # Anything else (Ctrl-C, an unexpected error) after the request may have left: the model may have
            # run, so the reservation is held as sent without reply, never left reserved for good.
            self.budget.mark_sent_without_reply(attempt, 'Anthropic request interrupted: ' + type(error).__name__)
            raise
        raw = self.run / 'raw_responses' / (attempt + '.json')
        dump(raw, response)
        usage = response.get('usage')
        cost = None
        if usage:
            cost = usage_cost(self.prices, usage)
            self.budget.settle(attempt, dict(total_cost_usd=cost, usage=usage))
        else:
            self.budget.mark_sent_without_reply(attempt, 'Anthropic replied without a usage receipt')
        dump(
            self._cache_path(request_hash),
            dict(
                request_hash=request_hash,
                attempt_id=attempt,
                raw_response=raw.relative_to(self.run).as_posix(),
                raw_sha256=filehash(raw),
            ),
        )
        return self._reply(raw, cost, False)


def usage_cost(entry, usage):
    """Settled cost from the reply's usage: uncached input, cache writes, cache reads and output.
    The prompt length that picks a long-prompt tier counts all three input kinds."""
    written = usage.get('cache_creation_input_tokens') or 0
    hits = usage.get('cache_read_input_tokens') or 0
    price = prices_for_prompt(entry, usage['input_tokens'] + written + hits)
    return (
        usage['input_tokens'] * price['input_per_million']
        + written * price.get('cache_write_per_million', price['input_per_million'])
        + hits * price['cached_input_per_million']
        + usage['output_tokens'] * price['output_per_million']
    ) / 1_000_000


def parse_json(text):
    """The one JSON object in a reply, also when wrapped in a code fence."""
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1] if '\n' in text else ''
        text = text.rsplit('```', 1)[0]
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        return None
    try:
        value = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None
