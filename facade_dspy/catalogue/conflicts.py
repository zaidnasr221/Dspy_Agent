"""Render distinct sourced claims in a common review format."""
from collections import defaultdict
import re

from facade_dspy.knowledge.numbers import NUMBER, printed_number
from facade_dspy.knowledge.rules import knowledge, norm


def is_ditto(value):
    return isinstance(value, str) and norm(value) in {
        norm(marker) for marker in knowledge('catalogue_conventions')['ditto_markers']
    }


def _numeric_text(value):
    match = re.fullmatch(rf'({NUMBER})\s*([a-zA-Z]+|")?', value.strip())
    if not match:
        return value
    number = format(printed_number(match[1]), 'f')
    if '.' in number:
        number = number.rstrip('0').rstrip('.')
    if number == '-0':
        number = '0'
    return number + (' ' + match[2].lower() if match[2] else '')


def claim_text(fact):
    value = fact.get('value')
    if isinstance(value, (list, tuple)):
        value = ' – '.join(claim_text({'value': item}) for item in value)
    elif isinstance(value, float):
        value = str(value)
    else:
        value = str(value)
    bound = {'minimum': 'min', 'maximum': 'max', 'min': 'min', 'max': 'max',
             'approx': 'approx'}.get(fact.get('bound'))
    value = _numeric_text(' '.join(str(item) for item in (value, fact.get('unit')) if item))
    return ' '.join(item for item in (bound, value) if item)


def claim_page(fact, fallback=None):
    return next((source['page'] for source in (fact.get('evidence') or ()) if isinstance(source, dict)
                 and source.get('page') is not None),
                (fact.get('provenance') or {}).get('pdf_page') or fact.get('page') or fallback)


def claim_pages(fact, fallback=None):
    sources = {source['page'] for source in (fact.get('evidence') or ())
               if isinstance(source, dict) and source.get('page') is not None}
    if page := claim_page(fact, fallback):
        sources.add(page)
    return sources


def _format_claims(values):
    return ' | '.join(
        f"{value} ({', '.join(f'p{page}' for page in sorted(pages)) or 'p?'})"
        for value, pages in sorted(values.items(), key=lambda item: (min(item[1], default=float('inf')), item[0]))
    )


def claim_conflict(facts):
    values = defaultdict(set)
    for fact, page in facts:
        if fact.get('value') is not None and not is_ditto(fact['value']):
            values[claim_text(fact)].update(claim_pages(fact, page))
    return _format_claims(values) if len(values) > 1 else None


def conflict_text(left, right, left_page=None, right_page=None):
    return claim_conflict([(left, left_page), (right, right_page)])


_CLAIM = re.compile(r'(.+?) \((p(?:\d+|\?)(?:, p(?:\d+|\?))*)\)$')


def consolidate_conflicts(lines, facts=()):
    """Merge already sourced conflicts by field, supplementing their page evidence."""
    fields = defaultdict(lambda: defaultdict(set))
    for line in lines:
        field, _, body = line.partition(': ')
        for fragment in re.split(r' \| | vs ', body):
            match = _CLAIM.fullmatch(fragment)
            if match and not is_ditto(match[1]):
                value = _numeric_text(match[1])
                fields[field][value].update(int(n) for n in re.findall(r'p(\d+)', match[2]))
    for field, fact, page in facts:
        if field in fields and fact.get('value') is not None and not is_ditto(fact['value']):
            value = claim_text(fact)
            if value in fields[field]:
                fields[field][value].update(claim_pages(fact, page))
    return [f'{field}: {_format_claims(values)}' for field, values in sorted(fields.items()) if len(values) > 1]
