"""Shared failures and secret redaction for the model backends."""

import errno
import os
import re

class ToolFailure(RuntimeError):
    pass

class ReplyRejected(ValueError):
    """A model reply that a check refuses on purpose (wrong page, undefined part, empty after pruning...):
    the region is left for review. Any other ValueError is a bug and stops the run."""

class NetworkFailure(ToolFailure):
    """The backend call did not reach the provider or got no complete reply."""

class ConnectionLost(NetworkFailure):
    """No connection to the provider at all: every other call would fail too, so the run stops and resumes."""

def no_connection(error):
    """The request never left: the host name is not found, the network is down or the connection is refused."""
    from socket import gaierror

    reason = getattr(error, 'reason', error)
    return isinstance(reason, (gaierror, ConnectionRefusedError)) or (
        isinstance(reason, OSError) and reason.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN)
    )

def network_errors():
    """What only the network raises during a backend call; a local file or encoding error is a bug."""
    import http.client
    import ssl
    from urllib.error import URLError

    return (URLError, TimeoutError, ConnectionError, ssl.SSLError, http.client.HTTPException)

class NetworkGuard:
    """The backend as the pipeline calls it: a network error of the call becomes NetworkFailure, an
    expected failure that skips the region; everything else is passed through unchanged."""

    def __init__(self, backend):
        self.inner = backend

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def execute(self, *args, **kwargs):
        try:
            return self.inner.execute(*args, **kwargs)
        except network_errors() as error:
            failure = ConnectionLost if no_connection(error) else NetworkFailure
            raise failure(f'{type(error).__name__}: {error}'[:500]) from error

# --fresh-read: while set, backends send a new (paid) request instead of replaying a saved reply.
FRESH_READ = __import__('contextvars').ContextVar('fresh_read', default=False)

class IncompleteRead(ToolFailure):
    pass  # the reply was cut short by its size: a smaller region may fit

class MalformedReply(ToolFailure):
    pass  # the reply was complete but not valid JSON for the schema: read again, never split

class ProviderRejected(ToolFailure):
    pass  # the provider answered with an error status (400, 404, 413, 5xx...): nothing was generated or billed

class ModelRefusal(ToolFailure):
    pass  # the model declined to answer; replayed from the saved reply, so a retry does not pay again

class AuthenticationFailure(ToolFailure):
    pass

class InsufficientCredits(ToolFailure):
    pass

class RateLimitFailure(ToolFailure):
    retry_after = None  # seconds the provider asked to wait, when it named them

# What stops every call, not one region: the run stops, and the next run reads the region again by itself.
RUN_STOPS = (AuthenticationFailure, InsufficientCredits, RateLimitFailure, ConnectionLost)

def redact(text):
    for name in ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY'):
        key = os.environ.get(name)
        if key:
            text = text.replace(key, '[REDACTED]')
    return re.sub(r'sk-[A-Za-z0-9_-]{20,}', '[REDACTED]', text)
