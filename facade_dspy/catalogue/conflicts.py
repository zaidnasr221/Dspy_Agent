"""Render distinct sourced claims in a common review format."""

from collections import defaultdict
import re

from facade_dspy.knowledge.numbers import NUMBER, printed_number
from facade_dspy.knowledge.rules import knowledge, norm
from facade_dspy.catalogue.scope import canonical_material, parse_count


def is_ditto(value):
    return isinstance(value, str) and norm(value) in {
        norm(marker) for marker in knowledge('catalogue_conventions')['ditto_markers']
    }


def _numeric_text(value):
    match = re.fullmatch(rf'({NUMBER})\s*([a-zA-Z][a-zA-Z/²³]*|")?', value.strip())  # '265.0 g/m' is '265 g/m'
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
    bound = {'minimum': 'min', 'maximum': 'max', 'min': 'min', 'max': 'max', 'approx': 'approx'}.get(fact.get('bound'))
    value = _numeric_text(' '.join(str(item) for item in (value, fact.get('unit')) if item))
    per = f"per {fact['per']}" if fact.get('per') else None  # '2 per transom' is not '2 per panel'
    return ' '.join(item for item in (bound, value, per) if item)


def claim_page(fact, fallback=None):
    return next(
        (
            source['page']
            for source in (fact.get('evidence') or ())
            if isinstance(source, dict) and source.get('page') is not None
        ),
        (fact.get('provenance') or {}).get('pdf_page') or fact.get('page') or fallback,
    )


def claim_pages(fact, fallback=None):
    sources = {
        source['page']
        for source in (fact.get('evidence') or ())
        if isinstance(source, dict) and source.get('page') is not None
    }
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


def _canonical(field, value):
    """Same printed meaning, different wording ('2' / '2 pieces', 'stainless' / 'stainless steel')."""
    name = field.split('_')[0] if field else ''
    if name == 'quantity':
        bound, _, text = value.partition(' ') if value.split(' ', 1)[0] in ('min', 'max') else ('', '', value)
        count = parse_count(text)
        if count is not None:
            return f"{bound} {count[0]} {count[2] or ''}".strip()
    if field == 'material':
        return canonical_material(value)
    # One printed value written two ways ('7 – 9 mm', '7-9'; '16 mm', '16'): mm is the catalogue unit.
    match = re.fullmatch(rf'({NUMBER})(?:\s*[-–—]\s*({NUMBER}))?(?:\s*mm)?', value.strip())
    return '-'.join(part for part in match.groups() if part) if match else value


def consolidate_conflicts(lines, facts=()):
    """Merge already sourced conflicts by field, supplementing their page evidence."""
    fields = defaultdict(lambda: defaultdict(set))
    shown = defaultdict(dict)
    for line in lines:
        field, _, body = line.partition(': ')
        for fragment in re.split(r' \| | vs ', body):
            match = _CLAIM.fullmatch(fragment)
            if match and not is_ditto(match[1]):
                value = _numeric_text(match[1])
                key = _canonical(field, value)
                shown[field].setdefault(key, value)
                fields[field][key].update(int(n) for n in re.findall(r'p(\d+)', match[2]))
    for field, fact, page in facts:
        if field in fields and fact.get('value') is not None and not is_ditto(fact['value']):
            key = _canonical(field, claim_text(fact))
            if key in fields[field]:
                fields[field][key].update(claim_pages(fact, page))
    return [
        f'{field}: {_format_claims({shown[field][key]: pages for key, pages in values.items()})}'
        for field, values in sorted(fields.items())
        if len(values) > 1
    ]
