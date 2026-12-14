"""OpenAI Responses vision backend for bounded catalogue extraction."""

import base64
import json
import os

from cwc_catalogue.backends.http import HttpBackend
from cwc_catalogue.backends.model import model_prices
from cwc_catalogue.core.storage import dump, filehash, objecthash, read
from cwc_catalogue.core.tool_protocol import (
    AuthenticationFailure,
    FRESH_READ,
    IncompleteRead,
    InsufficientCredits,
    MalformedReply,
    RateLimitFailure,
    ToolFailure,
)
from cwc_catalogue.contracts.prompts import IDENTITY_RULES, READING_RULES, RELATION_RULES, REVIEW_RULES

def _texts(response):
    """The text parts of a reply's messages."""
    return [
        part['text']
        for item in response.get('output', [])
        if item['type'] == 'message'
        for part in item.get('content', [])
        if part['type'] == 'output_text'
    ]

class OpenAIResponses(HttpBackend):
    name, url, count_endpoint = 'OpenAI', 'https://api.openai.com/v1/responses', '/input_tokens'

    def __init__(self, run, budget, model, *, reasoning_effort='medium'):
        self.run, self.budget, self.model = run, budget, model.removeprefix('openai/')
        self.reasoning_effort = reasoning_effort
        self.prices = model_prices('openai', self.model)  # refuses a model without prices
        self.key = os.environ.get('OPENAI_API_KEY', '').strip()
        if not self.key:
            raise AuthenticationFailure('Set OPENAI_API_KEY for the OpenAI backend')

    def timeout(self, endpoint, payload):
        # Replies are not streamed, so the wait grows with the output cap (as for Anthropic); counting is quick.
        return 60 if endpoint == self.count_endpoint else max(300, 120 + payload.get('max_output_tokens', 0) // 40)

    def headers(self):
        return {'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json'}

    @classmethod
    def failure(cls, code, message):
        if 'insufficient_quota' in message:
            return InsufficientCredits('OpenAI quota rejected the request: ' + message)
        if code == 429:
            return RateLimitFailure('OpenAI rate limit: ' + message)
        return None

    def _completed(self, raw):
        response = read(raw)
        outputs = _texts(response)
        if response.get('status') != 'completed' or not outputs:
            return None
        try:
            output = json.loads(''.join(outputs))
        except ValueError:
            return None  # not JSON: nothing to replay, the next request is paid
        return dict(
            output=output,
            raw_response=raw.relative_to(self.run).as_posix(),
            usage=response.get('usage'),
            reported_cost_usd=0,
            cache_hit=True,
            backend='openai',
            model=self.model,
            reasoning_effort=self.reasoning_effort,
        )

    def saved_reply(self, request_hash):
        """A complete reply already paid for this exact request (same prompt, images, model, settings).
        Recorded in tool_cache with the raw file's hash; replies paid before that index existed are
        found through the budget ledger, which records each request's hash and attempt."""
        index = self._cache_path(request_hash)
        if index.exists():
            saved = read(index)
            raw = self.run / saved['raw_response']
            if (
                saved.get('request_hash') != request_hash
                or not raw.exists()
                or filehash(raw) != saved.get('raw_sha256')
            ):
                raise ToolFailure('Saved OpenAI reply changed; no request sent')
            return self._completed(raw)
        ledger = self.run / 'cost_ledger.json'
        for row in reversed(read(ledger) if ledger.exists() else []):
            raw = self.run / 'raw_responses' / (row['attempt_id'] + '.json')
            if row.get('request_hash') == request_hash and row.get('status') == 'settled' and raw.exists():
                reply = self._completed(raw)
                if reply is not None:
                    return reply
        return None

    def execute(self, task, prompt, schema, folder):
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix in {'.png', '.json', '.txt'})
        # The fixed rules go in their own block with a cache breakpoint; the text sent is unchanged.
        rules = (READING_RULES, REVIEW_RULES, RELATION_RULES, IDENTITY_RULES)
        fixed = next((r for r in rules if prompt.startswith(r)), '')
        schema = json.dumps(schema, ensure_ascii=False)
        rest = prompt[len(fixed) :] + '\nReturn one JSON object matching this schema: ' + schema
        content = [{'type': 'input_text', 'text': fixed, 'prompt_cache_breakpoint': {'mode': 'explicit'}}] * bool(fixed)
        content.append({'type': 'input_text', 'text': rest})
        for path in files:
            if path.suffix == '.png':
                content.append({'type': 'input_text', 'text': path.name})
                content.append(
                    {
                        'type': 'input_image',
                        'detail': 'high',
                        'image_url': 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode(),
                    }
                )
            else:
                content.append({'type': 'input_text', 'text': path.name + '\n' + path.read_text(encoding='utf-8')})
        base = dict(
            model=self.model,
            input=[dict(role='user', content=content)],
            reasoning={'effort': self.reasoning_effort},
            text={'format': {'type': 'json_object'}},
            prompt_cache_options={'mode': 'explicit'},
        )
        maximum = {
            'identity': 1500,
            'extraction': 24000 if self.reasoning_effort == 'medium' else 16000,  # reasoning tokens count too
            'relation_check': 8000,
            'review': 6000 if self.reasoning_effort == 'medium' else 4000,  # replies seen: under 2000
            'coverage_check': 2000,
            'field_mapping': 8000,
        }[task]
        request_hash = objecthash(base)
        saved = None if FRESH_READ.get() else self.saved_reply(request_hash)
        if saved is not None:
            return saved  # the same request was paid before: replay its reply at no cost
        count = self.request('/input_tokens', {k: base[k] for k in ('model', 'input', 'text')})['input_tokens']
        price = self.prices
        if count > price['max_standard_input_tokens']:
            raise ToolFailure('OpenAI input exceeds the standard-rate token threshold')
        # Bound input at the cache-write rate and output at the enforced token limit.
        write = price.get('cache_write_per_million', price['input_per_million'])
        reserve = (count * write + maximum * price['output_per_million']) / 1_000_000
        attempt = self.budget.reserve(
            request_hash,
            dict(backend='OpenAI Responses', model=self.model, input_tokens=count, max_output_tokens=maximum),
            amount=reserve,
        )
        response = self.paid(attempt, dict(base, max_output_tokens=maximum, store=False))
        raw = self.run / 'raw_responses' / (attempt + '.json')
        dump(raw, response)
        self.save_reply(request_hash, attempt, raw)
        usage = response.get('usage')
        cost = None
        if usage:
            details = usage.get('input_tokens_details') or {}
            cached, written = details.get('cached_tokens', 0), details.get('cache_write_tokens', 0)
            cost = (
                (usage['input_tokens'] - cached - written) * price['input_per_million']
                + cached * price['cached_input_per_million']
                + written * write
                + usage['output_tokens'] * price['output_per_million']
            ) / 1_000_000
            self.budget.settle(attempt, dict(total_cost_usd=cost, usage=usage))
        else:
            self.budget.mark_sent_without_reply(attempt, 'OpenAI replied without a usage receipt')
        if response.get('status') != 'completed':
            details = response.get('incomplete_details')
            if (details or {}).get('reason') == 'max_output_tokens':
                raise IncompleteRead(f'OpenAI {task} incomplete: {details}')  # cut short by size
            raise ToolFailure(f'OpenAI {task} not completed: {details}')
        outputs = _texts(response)
        if not outputs:
            raise ToolFailure('OpenAI completed without JSON output')
        try:
            output = json.loads(''.join(outputs))
        except ValueError as error:
            raise MalformedReply(f'OpenAI {task} reply is not valid JSON; raw response retained: {raw.name}') from error
        return dict(
            output=output,
            raw_response=raw.relative_to(self.run).as_posix(),
            usage=usage,
            reported_cost_usd=cost,
            cache_hit=False,
            backend='openai',
            model=self.model,
            reasoning_effort=self.reasoning_effort,
        )
