"""Construct configured backends without coupling model selection to adapters."""


def make_backend_factory(config, command=None, cli_budget=0.15, accept_estimates=False, reasoning_effort=None):
    """Keep the existing (run, budget) factory injection contract."""

    def factory(run, budget):
        if config.backend == 'openai':
            from facade_dspy.backends.openai_api import OpenAIResponses

            return OpenAIResponses(
                run, budget, config.model, **({'reasoning_effort': reasoning_effort} if reasoning_effort else {})
            )
        if config.backend == 'anthropic':
            from facade_dspy.backends.anthropic_api import AnthropicMessages

            return AnthropicMessages(run, budget, config.model)
        if config.backend == 'claude-code':
            from facade_dspy.backends.claude_tool import ClaudeCode

            return ClaudeCode(run, budget, command, config.model, cli_budget, accept_estimates=accept_estimates)
        from facade_dspy.backends.opencode_tool import OpenCode

        return OpenCode(run, budget, command=command, model=config.model, accept_estimates=accept_estimates)

    return factory


def side_tool_backend(args, run, out, budget, reasoning_effort=None):
    """The backend a side tool calls, built exactly like the main pipeline's."""
    from facade_dspy.backends.model import side_tool_config

    config = side_tool_config(run, args.backend, args.model)
    command = [args.backend_executable] if args.backend_executable else None
    return make_backend_factory(
        config, command, accept_estimates=args.accept_cli_cost_estimates, reasoning_effort=reasoning_effort
    )(out, budget)
