"""Shared failures and secret redaction for independent CLI adapters."""

import os
import re


class ToolFailure(RuntimeError):
    pass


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
    pass


def required_read_files(task, images):
    if task == 'identity':
        return set(images)
    required = {'source.png', 'focus.png'}
    if task == 'review':
        required.add('proposal.json')
    elif task == 'relation_check':
        required.add('relations.json')
    return required


def redact(text):
    for name in ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY'):
        key = os.environ.get(name)
        if key:
            text = text.replace(key, '[REDACTED]')
    return re.sub(r'sk-[A-Za-z0-9_-]{20,}', '[REDACTED]', text)
