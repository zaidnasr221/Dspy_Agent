"""What the OpenAI and Anthropic backends share: sending a request (a DNS failure and a rate limit are retried,
nothing else), naming the failure of an error status, and holding or releasing the reservation of a paid call."""

import json
import random
from socket import gaierror
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from cwc_catalogue.core.storage import dump, filehash
from cwc_catalogue.core.tool_protocol import (
    AuthenticationFailure,
    InsufficientCredits,
    ProviderRejected,
    RateLimitFailure,
    redact,
)

RATE_LIMIT_WAITS = (5, 10, 20, 40, 60)  # seconds before each retry when the provider names no wait
LONGEST_RATE_LIMIT_WAIT = 120  # a longer wait (a daily limit) stops the run instead

class HttpBackend:
    name = ''  # the provider, in every message: OpenAI, Anthropic
    url = ''
    count_endpoint = ''  # counting tokens: quick, and safe to send again after a dropped connection

    def timeout(self, endpoint, payload):
        return 300

    @classmethod
    def failure(cls, code, message):
        """The failure an error status stands for; None when it is only a rejected request."""
        return None

    def request(self, endpoint, payload):
        """The reply; a rate limit is waited out (the provider's retry-after, else RATE_LIMIT_WAITS) up to five
        times. A rate-limited request generated nothing, so sending it again is not paid twice."""
        for retry, fallback in enumerate((*RATE_LIMIT_WAITS, None), 1):
            try:
                return self._request(endpoint, payload)
            except RateLimitFailure as failure:
                wait = fallback if failure.retry_after is None else failure.retry_after
                if fallback is None or wait > LONGEST_RATE_LIMIT_WAIT:
                    raise
                wait += random.uniform(0, 1)  # workers limited together do not all come back at once
                print(
                    f'[rate-limit] {self.name}: waiting {wait:.0f}s (retry {retry}/{len(RATE_LIMIT_WAITS)})', flush=True
                )
                sleep(wait)

    def _request(self, endpoint, payload):
        req = Request(self.url + endpoint, json.dumps(payload).encode(), self.headers())
        timeout = self.timeout(endpoint, payload)
        for delay in (2, 4, 8, 16, None):
            try:
                return self._send(req, timeout)
            except URLError as error:
                safe_to_retry = isinstance(error.reason, gaierror) or (
                    endpoint == self.count_endpoint and 'EOF occurred' in str(error.reason)
                )
                if delay is None or not safe_to_retry:
                    raise
                sleep(delay)

    @classmethod
    def _send(cls, req, timeout=300):
        try:
            with urlopen(req, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as error:
            message = redact(error.read().decode(errors='replace')[:2000])
            if error.code in (401, 403):
                raise AuthenticationFailure(f'{cls.name} authentication or access rejected: ' + message) from None
            failure = cls.failure(error.code, message) or ProviderRejected(f'{cls.name} HTTP {error.code}: {message}')
            if isinstance(failure, RateLimitFailure):
                failure.retry_after = retry_after(error.headers)
            raise failure from None

    def paid(self, attempt, payload):
        """The reply to a reserved request. An error status or no connection means nothing was generated, so
        the reservation is released; once the request may have reached the model it is held as sent without
        reply, never left reserved for good."""
        try:
            return self.request('', payload)
        except (AuthenticationFailure, InsufficientCredits, RateLimitFailure, ProviderRejected):
            self.budget.release_unused(attempt, f'{self.name} rejected the request before generation')
            raise
        except URLError as error:
            if isinstance(error.reason, (gaierror, ConnectionRefusedError)):
                self.budget.release_unused(attempt, f'Could not connect to {self.name}; nothing was sent')
            else:
                self.budget.mark_sent_without_reply(
                    attempt, f'{self.name} request sent, no reply: ' + str(error.reason)[:200]
                )
            raise
        except OSError as error:  # a read timeout or reset while waiting for the reply
            self.budget.mark_sent_without_reply(attempt, f'{self.name} request sent, no reply: ' + str(error)[:200])
            raise
        except BaseException as error:  # Ctrl-C or an unexpected error after the request may have left
            self.budget.mark_sent_without_reply(attempt, f'{self.name} request interrupted: ' + type(error).__name__)
            raise

    def _cache_path(self, request_hash):
        return self.run / 'tool_cache' / f'{self.name.lower()}-{request_hash}.json'

    def save_reply(self, request_hash, attempt, raw):
        """Index a paid reply by its request, so the same request is replayed at no cost."""
        dump(
            self._cache_path(request_hash),
            dict(
                request_hash=request_hash,
                attempt_id=attempt,
                raw_response=raw.relative_to(self.run).as_posix(),
                raw_sha256=filehash(raw),
            ),
        )

def retry_after(headers):
    """Seconds the provider asks to wait (retry-after-ms or retry-after in seconds); None when it names none."""
    for name, scale in (('retry-after-ms', 1000), ('retry-after', 1)):
        try:
            return float((headers or {}).get(name)) / scale
        except (TypeError, ValueError):
            continue
    return None
