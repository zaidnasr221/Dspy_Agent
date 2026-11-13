"""Construct configured backends without coupling model selection to adapters."""


def make_backend_factory(config,command=None,cli_budget=.15,accept_estimates=False):
    """Keep the existing (run, budget) factory injection contract."""
    def factory(run,budget):
        if config.backend=='openai':
            from facade_dspy.backends.openai_api import OpenAIResponses
            return OpenAIResponses(run,budget,config.model)
        if config.backend=='claude-code':
            from facade_dspy.backends.claude_tool import ClaudeCode
            return ClaudeCode(run,budget,command,config.model,cli_budget,accept_estimates=accept_estimates)
        from facade_dspy.backends.opencode_tool import OpenCode
        return OpenCode(run,budget,command=command,model=config.model,accept_estimates=accept_estimates)
    return factory
