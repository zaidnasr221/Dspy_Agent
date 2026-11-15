import re
from pathlib import Path

from facade_dspy.pipeline import agent


def test_production_code_and_prompts_exclude_catalogue_examples():
    package = Path(agent.__file__).resolve().parents[1]
    catalogue_tokens = re.compile(
        r'LA02|TECHNAL|ALUPCO|Géode|Geode|32374|50SG|235\s?918|235456|\b14\.5\b',
        re.IGNORECASE,
    )
    for path in package.rglob('*.py'):
        assert not catalogue_tokens.search(path.read_text(encoding='utf-8')), path
    for name in ('READING_RULES', 'REVIEW_RULES', 'RELATION_RULES'):
        prompt = getattr(agent, name)
        assert not catalogue_tokens.search(prompt), name
        assert not re.search(r'\b(?:page\s+\d+|(?:100|130|150|180)\s*mm)\b', prompt, re.I), name
        assert not re.search(r'\b(?:d/2|n\.d)\b', agent._READING_RULES_TEMPLATE), name
