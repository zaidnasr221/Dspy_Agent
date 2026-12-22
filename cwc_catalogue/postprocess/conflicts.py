"""Render distinct sourced claims in a common review format."""

from collections import defaultdict
from functools import lru_cache
import json
import re

from cwc_catalogue.knowledge.numbers import BOUND_WORDS, NUMBER, printed_number
from cwc_catalogue.knowledge.rules import knowledge, label_words, norm
from cwc_catalogue.postprocess.scope import canonical_material, parse_count

def is_ditto(value):
    markers = tuple(knowledge('catalogue_conventions')['ditto_markers'])
    return isinstance(value, str) and norm(value) in _ditto_markers(markers)

@lru_cache(maxsize=8)
def _ditto_markers(markers):
    return frozenset(norm(marker) for marker in markers)

@lru_cache(maxsize=65536)  # the same printed values are compared many times while a catalogue is published
def _numeric_text(value):
    match = re.fullmatch(rf'({NUMBER})\s*([a-zA-Z][a-zA-Z/²³⁴]*|"|°)?', value.strip())  # '265.0 g/m' is '265 g/m'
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
    return _claim_text(value, fact.get('unit'), fact.get('bound'), fact.get('per'))

@lru_cache(maxsize=65536, typed=True)  # typed: 1, 1.0 and True are printed differently
def _claim_text(value, unit, bound, per):
    text = str(value) if isinstance(value, float) else ' '.join(str(value).split())  # a cell's line breaks are spaces
    text = _numeric_text(' '.join(str(item) for item in (text, unit) if item))
    per = f'per {per}' if per else None  # '2 per transom' is not '2 per panel'
    return ' '.join(item for item in (BOUND_WORDS.get(bound), text, per) if item)

def place_of(fact):
    """Where an installation value is printed: [condition, rail, datum, rail end], each as printed in words (a
    rail's words in any order); the other end of a rail is another place (rule 7.1)."""
    end = (fact.get('edge_reference') or {}).get('rail_end')
    return [*_place_words(fact.get('condition'), fact.get('rail'), fact.get('datum')), end]

@lru_cache(maxsize=65536)
def _place_words(condition, rail, datum):
    return label_words(condition), ' '.join(sorted(label_words(rail).split())), label_words(datum)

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

def _claims(values):
    """{printed value: pages} as claims, in review order (first page, then value); no page is 'p?'."""
    ordered = sorted(values.items(), key=lambda item: (min(item[1], default=float('inf')), item[0]))
    return [dict(value=value, pages=sorted(pages)) for value, pages in ordered]

def find_conflict(field, facts):
    """A conflict: one field, two or more different printed values, each with the pages it is printed on, as
    dict(field=..., claims=[dict(value=..., pages=[...]), ...]); None when the facts agree.
    facts: (fact, fallback page) pairs."""
    values = defaultdict(set)
    for fact, page in facts:
        if fact.get('value') is not None and not is_ditto(fact['value']):
            values[claim_text(fact)].update(claim_pages(fact, page))
    return dict(field=field, claims=_claims(values)) if len(values) > 1 else None

def conflict_text(conflict):
    """The review wording, written only where a person reads it: 'field: a (p22) | b (p25, p30)', with where an
    installation value is printed: 'edge_spacing (top, x0): ...'."""
    claims = ' | '.join(
        f"{claim['value']} ({', '.join(f'p{page}' for page in claim['pages']) or 'p?'})" for claim in conflict['claims']
    )
    condition, rail, datum, end = (list(conflict.get('place') or []) + [None] * 4)[:4]
    where = ', '.join(part for part in (rail, end, condition, datum) if part)
    return f"{conflict['field']}{f' ({where})' if where else ''}: {claims}"

def value_key(field, fact):
    """One printed value, whatever its wording: the same key for '2' and '2 pieces', 'stainless' and 'stainless
    steel', '16 mm' and '16', 'Black' and 'black' (engineer: the same value everywhere - choosing a value, asking
    about it, and merging its question)."""
    return _canonical(field, _numeric_text(claim_text(fact)))

@lru_cache(maxsize=65536)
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
    match = re.fullmatch(rf'({NUMBER})(?:\s*[-–—]\s*({NUMBER}))?(?:\s*mm)?', value.strip(), re.I)
    # 'Black' and 'black' are one value: the deliverables are lowercase.
    return '-'.join(part for part in match.groups() if part) if match else ' '.join(value.casefold().split())

def merge_conflicts(conflicts, facts=()):
    """One conflict per field and place (an installation value's rail end or condition is its own question):
    claims of the same printed meaning ('16 mm', '16') are one claim with all their pages, and the pages of
    matching facts printed at that place are added; a field left with one value has no conflict."""
    found = defaultdict(lambda: defaultdict(set))
    shown = defaultdict(dict)
    for conflict in conflicts:
        where = (conflict['field'], tuple(conflict.get('place') or ()))
        for claim in conflict['claims']:
            if not is_ditto(claim['value']):
                value = _numeric_text(claim['value'])
                key = _canonical(conflict['field'], value)
                shown[where].setdefault(key, value)
                found[where][key].update(claim['pages'])
    for field, fact, page in facts:
        if fact.get('value') is None or is_ditto(fact['value']):
            continue
        key = _canonical(field, claim_text(fact))
        for (name, place), values in found.items():
            if name == field and (not place or tuple(place_of(fact)) == place) and key in values:
                values[key].update(claim_pages(fact, page))
    return [
        dict(
            field=name,
            claims=_claims({shown[name, place][key]: pages for key, pages in values.items()}),
            **(dict(place=list(place)) if place else {}),
        )
        for (name, place), values in sorted(found.items(), key=lambda item: (item[0][0], json.dumps(item[0][1])))
        if len(values) > 1
    ]
