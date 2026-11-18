"""OpenAI Responses vision backend for bounded catalogue extraction."""

import base64
import json
import os
import sys
from socket import gaierror
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from facade_dspy.backends.model import openai_prices
from facade_dspy.core.storage import dump, filehash, objecthash, read
from facade_dspy.core.tool_protocol import (
    AuthenticationFailure,
    FRESH_READ,
    IncompleteRead,
    InsufficientCredits,
    MalformedReply,
    ProviderRejected,
    RateLimitFailure,
    ToolFailure,
    redact,
)


class OpenAIResponses:
    def __init__(self, run, budget, model, *, reasoning_effort='low'):
        self.run, self.budget, self.model = run, budget, model.removeprefix('openai/')
        self.reasoning_effort = reasoning_effort
        self.prices = openai_prices(self.model)  # refuses a model without prices
        self.key = os.environ.get('OPENAI_API_KEY', '').strip()
        if not self.key:
            raise AuthenticationFailure('Set OPENAI_API_KEY for the OpenAI backend')

    def request(self, endpoint, payload):
        req = Request(
            'https://api.openai.com/v1/responses' + endpoint,
            json.dumps(payload).encode(),
            {'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json'},
        )
        for delay in (2, 4, 8, 16, None):
            try:
                return self._send(req)
            except URLError as error:
                safe_to_retry = isinstance(error.reason, gaierror) or (
                    endpoint == '/input_tokens' and 'EOF occurred' in str(error.reason)
                )
                if delay is None or not safe_to_retry:
                    raise
                sleep(delay)

    @staticmethod
    def _send(req):
        try:
            with urlopen(req, timeout=300) as response:
                return json.load(response)
        except HTTPError as error:
            message = redact(error.read().decode(errors='replace')[:2000])
            if error.code in (401, 403):
                raise AuthenticationFailure('OpenAI authentication or access rejected: ' + message) from None
            if 'insufficient_quota' in message:
                raise InsufficientCredits('OpenAI quota rejected the request: ' + message) from None
            if error.code == 429:
                raise RateLimitFailure('OpenAI rate limit: ' + message) from None
            raise ProviderRejected(f'OpenAI HTTP {error.code}: {message}') from None

    def execute(self, task, prompt, schema, folder, heartbeat):
        mlflow = sys.modules.get('mlflow')
        if mlflow is None or mlflow.get_current_active_span() is None:
            return self._execute(task, prompt, schema, folder, heartbeat)
        from mlflow.tracing.attachments import Attachment

        with mlflow.start_span(name='OpenAI ' + task, span_type='LLM') as span:
            files = {}
            for path in sorted(folder.iterdir()):
                if path.suffix == '.png':
                    files[path.name] = Attachment.from_file(path)
                elif path.suffix in {'.txt', '.json'}:
                    files[path.name] = redact(path.read_text(encoding='utf-8'))
            span.set_inputs(dict(task=task, prompt=redact(prompt), output_schema=schema, evidence_files=files))
            result = self._execute(task, prompt, schema, folder, heartbeat)
            span.set_outputs(result['output'])
            span.set_attributes(
                {
                    'mlflow.llm.model': self.model,
                    'mlflow.llm.provider': 'openai',
                    'reasoning_effort': result.get('reasoning_effort', 'low'),
                    'reported_cost_usd': result.get('reported_cost_usd'),
                    'mlflow.chat.tokenUsage': result.get('usage') or {},
                }
            )
            return result

    def _cache_path(self, request_hash):
        return self.run / 'tool_cache' / f'openai-{request_hash}.json'

    def _completed(self, task, raw):
        response = read(raw)
        outputs = [
            part['text']
            for item in response.get('output', [])
            if item['type'] == 'message'
            for part in item.get('content', [])
            if part['type'] == 'output_text'
        ]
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

    def saved_reply(self, task, request_hash):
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
            return self._completed(task, raw)
        ledger = self.run / 'cost_ledger.json'
        for row in reversed(read(ledger) if ledger.exists() else []):
            raw = self.run / 'raw_responses' / (row['attempt_id'] + '.json')
            if row.get('request_hash') == request_hash and row.get('status') == 'settled' and raw.exists():
                reply = self._completed(task, raw)
                if reply is not None:
                    return reply
        return None

    def _execute(self, task, prompt, schema, folder, heartbeat):
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix in {'.png', '.json', '.txt'})
        content = [
            {
                'type': 'input_text',
                'text': prompt
                + '\nReturn one JSON object matching this schema: '
                + json.dumps(schema, ensure_ascii=False),
            }
        ]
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
        )
        maximum = {
            'identity': 1500,
            'extraction': 16000,
            'relation_check': 8000,
            'review': 12000 if self.reasoning_effort == 'medium' else 5000,
            'coverage_check': 2000,
        }[task]
        request_hash = objecthash(base)
        saved = None if FRESH_READ.get() else self.saved_reply(task, request_hash)
        if saved is not None:
            return saved  # the same request was paid before: replay its reply at no cost
        heartbeat()
        count = self.request('/input_tokens', {k: base[k] for k in ('model', 'input', 'text')})['input_tokens']
        price = self.prices
        if count > price['max_standard_input_tokens']:
            raise ToolFailure('OpenAI input exceeds the standard-rate token threshold')
        # Bound input at the uncached rate and output at the enforced token limit.
        reserve = (count * price['input_per_million'] + maximum * price['output_per_million']) / 1_000_000
        attempt = self.budget.reserve(
            request_hash,
            dict(backend='OpenAI Responses', model=self.model, input_tokens=count, max_output_tokens=maximum),
            amount=reserve,
        )
        try:
            response = self.request('', dict(base, max_output_tokens=maximum, store=False))
        except (AuthenticationFailure, InsufficientCredits, RateLimitFailure, ProviderRejected):
            # The provider answered with an error status: nothing was generated, so nothing stays reserved.
            self.budget.release_unused(attempt, 'OpenAI rejected the request before generation')
            raise
        except URLError as error:
            # Not connected: nothing was sent. A timeout or a reset after sending keeps the reservation,
            # because the model may have run and been billed.
            if isinstance(error.reason, (gaierror, ConnectionRefusedError)):
                self.budget.release_unused(attempt, 'Could not connect to OpenAI; nothing was sent')
            else:
                self.budget.mark_sent_without_reply(
                    attempt, 'OpenAI request sent, no reply: ' + str(error.reason)[:200]
                )
            raise
        except OSError as error:  # a read timeout or reset while waiting for the reply
            self.budget.mark_sent_without_reply(attempt, 'OpenAI request sent, no reply: ' + str(error)[:200])
            raise
        except BaseException as error:
            # Anything else (Ctrl-C, an unexpected error) after the request may have left: the model may have
            # run, so the reservation is held as sent without reply, never left reserved for good.
            self.budget.mark_sent_without_reply(attempt, 'OpenAI request interrupted: ' + type(error).__name__)
            raise
        raw = self.run / 'raw_responses' / (attempt + '.json')
        dump(raw, response)
        dump(
            self._cache_path(request_hash),
            dict(
                request_hash=request_hash,
                attempt_id=attempt,
                raw_response=raw.relative_to(self.run).as_posix(),
                raw_sha256=filehash(raw),
            ),
        )
        usage = response.get('usage')
        cost = None
        if usage:
            cached = (usage.get('input_tokens_details') or {}).get('cached_tokens', 0)
            cost = (
                (usage['input_tokens'] - cached) * price['input_per_million']
                + cached * price['cached_input_per_million']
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
        outputs = [
            part['text']
            for item in response.get('output', [])
            if item['type'] == 'message'
            for part in item.get('content', [])
            if part['type'] == 'output_text'
        ]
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
