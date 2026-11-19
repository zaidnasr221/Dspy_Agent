"""Construct configured backends without coupling model selection to adapters."""


def make_backend_factory(config, reasoning_effort=None):
    """Keep the existing (run, budget) factory injection contract."""

    def factory(run, budget):
        if config.backend == 'openai':
            from facade_dspy.backends.openai_api import OpenAIResponses

            return OpenAIResponses(
                run, budget, config.model, **({'reasoning_effort': reasoning_effort} if reasoning_effort else {})
            )
        from facade_dspy.backends.anthropic_api import AnthropicMessages

        return AnthropicMessages(run, budget, config.model)

    return factory


def side_tool_backend(args, run, out, budget, reasoning_effort=None):
    """The backend a side tool calls, built exactly like the main pipeline's."""
    from facade_dspy.backends.model import side_tool_config

    config = side_tool_config(run, args.backend, args.model)
    return make_backend_factory(config, reasoning_effort=reasoning_effort)(out, budget)
