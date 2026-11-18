"""Single source of truth for backend/model defaults, selection and factories."""

from dataclasses import asdict, dataclass
import os
import re

# The direct OpenAI backend: one call per read, exact input-token pre-count and output cap.
# OpenCode and Claude Code stay available only when chosen explicitly.
DEFAULT_BACKEND = 'openai'
DEFAULT_MODELS = {
    'claude-code': 'claude-sonnet-5-5',
    'opencode': 'openai/gpt-6.1-sol',
    'openai': 'gpt-6.1-sol',
    'anthropic': 'claude-sonnet-5-5',
}
API_KEY_ENV = {
    'claude-code': 'ANTHROPIC_API_KEY',
    'opencode': 'OPENAI_API_KEY',
    'openai': 'OPENAI_API_KEY',
    'anthropic': 'ANTHROPIC_API_KEY',
}


def model_prices(provider, model):
    """Per-million-token prices of a direct-API vision model from knowledge/model_prices.json."""
    from facade_dspy.knowledge.rules import knowledge

    name = str(model or '').removeprefix('openai/')
    models = knowledge('model_prices')['models']
    entry = models.get(name)
    if not entry or entry.get('provider', provider) != provider or not entry.get('vision'):
        listed = sorted(m for m, e in models.items() if e.get('provider', provider) == provider)
        raise ValueError(
            f"No prices for the {provider} vision model '{name}': add it to knowledge/model_prices.json "
            f"(listed: {', '.join(listed)})"
        )
    return entry


def openai_prices(model):
    return model_prices('openai', model)


def prices_for_prompt(entry, prompt_tokens):
    """The prices that apply to a prompt of this many tokens (a long_prompt tier when it is over)."""
    tier = entry.get('long_prompt')
    if tier and prompt_tokens > tier['above_input_tokens']:
        return {**entry, **{k: v for k, v in tier.items() if k != 'above_input_tokens'}}
    return entry


def side_tool_config(run=None, backend=None, model=None):
    """Backend and model for a side tool: --backend/--model if given, else the ones of the main run it
    works on (its model_selection.json, also found from a published snapshot), else the defaults.
    So a side tool runs with the same settings as the pipeline that produced its input."""
    if not backend and run is not None:
        from pathlib import Path
        from facade_dspy.core.storage import read

        for folder in [Path(run), *Path(run).resolve().parents[:2]]:
            selection = folder / 'model_selection.json'
            if selection.is_file():
                saved = read(selection)
                backend, model = saved.get('backend'), model or saved.get('model')
                break
    return resolve_model(backend, model)


def add_side_backend_arguments(parser):
    parser.add_argument(
        '--backend', choices=tuple(DEFAULT_MODELS), help="Default: the main run's backend, else " + DEFAULT_BACKEND
    )
    parser.add_argument(
        '--model',
        help="Default: the main run's model, else the backend default "
        '(openai models must be listed in knowledge/model_prices.json)',
    )
    parser.add_argument('--backend-executable', help='Native executable for a CLI backend; never a shell command')
    parser.add_argument(
        '--accept-cli-cost-estimates', action='store_true', help='Required by CLI backends (Claude Code, OpenCode)'
    )


@dataclass(frozen=True)
class ModelConfig:
    backend: str
    model: str
    api_key_env: str

    def as_dict(self):
        return asdict(self)


def resolve_model(backend=None, model=None):
    backend = (backend or os.environ.get('FACADE_BACKEND') or DEFAULT_BACKEND).strip()
    if backend not in DEFAULT_MODELS:
        raise ValueError('Unknown backend; choose ' + ', '.join(DEFAULT_MODELS))
    model = (model or os.environ.get('FACADE_MODEL') or DEFAULT_MODELS[backend]).strip()
    if not model or re.search(r'\s', model):
        raise ValueError('Model must be a non-empty identifier without whitespace')
    if backend == 'opencode' and not re.fullmatch(r'openai/[A-Za-z0-9_.:-]+', model):
        raise ValueError('OpenCode uses the OpenAI API: select a vision/tool-capable openai/<model>')
    if backend in ('openai', 'anthropic'):
        model_prices(backend, model)
    if backend == 'claude-code' and model.startswith('openai/'):
        raise ValueError('An openai/<model> requires the opencode backend')
    return ModelConfig(backend, model, API_KEY_ENV[backend])


def add_model_arguments(parser):
    parser.add_argument(
        '--backend',
        choices=tuple(DEFAULT_MODELS),
        help='Backend override; otherwise FACADE_BACKEND or ' + DEFAULT_BACKEND,
    )
    parser.add_argument('--model', help='Model override; otherwise FACADE_MODEL or the backend default in model.py')
    parser.add_argument(
        '--backend-executable', help='Native executable for the selected backend; never a shell command'
    )
