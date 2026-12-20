"""Single source of truth for backend/model defaults, selection and factories."""

from dataclasses import asdict, dataclass
import os
import re
from cwc_catalogue.core.storage import read

# The direct OpenAI backend: one call per read, exact input-token pre-count and output cap.
DEFAULT_BACKEND = 'openai'
DEFAULT_MODELS = {'openai': 'gpt-6.2-astra', 'anthropic': 'claude-sonnet-5-5'}
API_KEY_ENV = {'openai': 'OPENAI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY'}

def model_prices(provider, model):
    """Per-million-token prices of a direct-API vision model from knowledge/model_prices.json."""
    from cwc_catalogue.knowledge.rules import knowledge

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

        for folder in [Path(run), *Path(run).resolve().parents[:2]]:
            selection = folder / 'model_selection.json'
            if selection.is_file():
                saved = read(selection)
                backend, model = saved.get('backend'), model or saved.get('model')
                break
    return resolve_model(backend, model)

@dataclass(frozen=True)
class ModelConfig:
    backend: str
    model: str
    api_key_env: str

    def as_dict(self):
        return asdict(self)

def refuse_old_settings():
    """The settings are CWC_* variables: one still named FACADE_* (in .env or the shell) would be ignored in silence."""
    old = sorted(name for name in os.environ if name.startswith('FACADE_'))
    if old:
        renamed = ', '.join(f'{name} -> CWC_{name.removeprefix("FACADE_")}' for name in old)
        raise ValueError(f'Rename these settings (in .env or the shell): {renamed}')

def resolve_model(backend=None, model=None):
    refuse_old_settings()
    backend = (backend or os.environ.get('CWC_BACKEND') or DEFAULT_BACKEND).strip()
    if backend not in DEFAULT_MODELS:
        raise ValueError('Unknown backend; choose ' + ', '.join(DEFAULT_MODELS))
    model = (model or os.environ.get('CWC_MODEL') or DEFAULT_MODELS[backend]).strip()
    if not model or re.search(r'\s', model):
        raise ValueError('Model must be a non-empty identifier without whitespace')
    model_prices(backend, model)
    return ModelConfig(backend, model, API_KEY_ENV[backend])

def add_model_arguments(parser, side_tool=False):
    """--backend and --model; a side tool defaults to the main run's backend and model."""
    if side_tool:
        backend = "Default: the main run's backend, else " + DEFAULT_BACKEND
        model = "Default: the main run's model, else the backend default (openai models must be listed in knowledge/model_prices.json)"
    else:
        backend = 'Backend override; otherwise CWC_BACKEND or ' + DEFAULT_BACKEND
        model = 'Model override; otherwise CWC_MODEL or the backend default in model.py'
    parser.add_argument('--backend', choices=tuple(DEFAULT_MODELS), help=backend)
    parser.add_argument('--model', help=model)

def make_backend_factory(config):
    """Keep the existing (run, budget) factory injection contract."""

    def factory(run, budget):
        if config.backend == 'openai':
            from cwc_catalogue.backends.openai_api import OpenAIResponses

            return OpenAIResponses(run, budget, config.model)
        from cwc_catalogue.backends.anthropic_api import AnthropicMessages

        return AnthropicMessages(run, budget, config.model)

    return factory

def side_tool_backend(args, run, out, budget):
    """The backend a side tool calls, built exactly like the main pipeline's."""
    config = side_tool_config(run, args.backend, args.model)
    return make_backend_factory(config)(out, budget)
