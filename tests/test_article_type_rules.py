"""The reader and the reviewer judge article_type by one definition, so a reviewer never reports a reading
that follows the reading rules as an error (a gasket measured by length is a parameter)."""

from facade_dspy.pipeline.agent import ARTICLE_TYPES, READING_RULES, REVIEW_RULES


def test_reader_and_reviewer_share_the_article_type_definition():
    assert ARTICLE_TYPES in READING_RULES and ARTICLE_TYPES in REVIEW_RULES
    assert '{article_types}' not in READING_RULES + REVIEW_RULES


def test_the_definition_decides_by_the_printed_description():
    for phrase in ('length that changes with the facade size', 'fixed printed length placed at intervals', 'gasket'):
        assert phrase in ARTICLE_TYPES
