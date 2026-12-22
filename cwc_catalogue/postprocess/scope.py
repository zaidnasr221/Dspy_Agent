"""Output-side scope and wording rules from knowledge/scope_rules.json.

Nothing here is an extraction input: changing these rules only changes how saved readings are
exported, never what the model is asked or which pages are re-read.
"""

import re
from functools import lru_cache

from cwc_catalogue.knowledge.numbers import alternatives, count_token, length_units, printed_count
from cwc_catalogue.knowledge.rules import field_names, knowledge, norm

def _rules():
    return knowledge('scope_rules')

@lru_cache(maxsize=None)
def _words(name):
    # the words of a count are the quantity's (field_names.json); the others are this file's
    words = sorted(field_names('quantity').get(name) or _rules()[name], key=len, reverse=True)
    return r'(?:' + '|'.join(re.escape(w).replace(r'\ ', r'[\s-]+') for w in words) + r')'

def _has(name, text):
    return bool(text) and re.search(r'(?<![\w])' + _words(name) + r'(?![\w])', str(text), re.I) is not None

def non_curtain_wall(text):
    """True when a detail title/heading names a door, window, vent or their hardware."""
    return _has('non_curtain_wall_markers', text)

def page_share():
    return float(_rules()['non_curtain_wall_page_share'])

def unnumbered_roles():
    """Roles a part with a printed article number never takes (the infill itself, not a part)."""
    return frozenset(_rules().get('unnumbered_roles', ()))

def _basis():
    """What a count is per: words ('side', 'shadow box frame'), or a printed length ('300 mm', '1 m'); never a bare
    number ('2 / 2' is two counts) nor another value ('a | b')."""
    units = alternatives(length_units())
    return rf'(?:\d+(?:[.,]\d+)?\s*(?:{units})\b[^|]*?|[^\d\s|][^|]*?)'

@lru_cache(maxsize=None)
def _count_pattern():
    unit = _words('count_unit_words')
    per = _words('count_per_words')
    low = _words('count_minimum_words')
    high = _words('count_maximum_words')
    return re.compile(
        rf'^\s*(?:(?P<low>{low})\s*)?(?:(?P<high>{high})\s*)?(?P<n>{count_token()})\s*(?:{unit}\b\.?)?\s*'
        rf'(?:(?:{per})\s*(?P<per>{_basis()}))?\s*$',  # '2 / 2' is two counts; 'a | b' two values
        re.I,
    )

def parse_count(text):
    """'2 per transom' -> (2, 'minimum'|'maximum'|None, 'transom'); None when not a count."""
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return (int(text), None, None) if float(text).is_integer() else None
    match = _count_pattern().fullmatch(str(text).strip())
    if not match:
        return None
    count = printed_count(match['n'])
    if count is None:
        return None
    bound = 'minimum' if match['low'] else 'maximum' if match['high'] else None
    per = norm(match['per']).strip(' .') if match['per'] else None
    return count, bound, per or None

@lru_cache(maxsize=None)
def _range_pattern():
    unit, per = _words('count_unit_words'), _words('count_per_words')
    return re.compile(
        rf'^\s*(?P<a>{count_token()})\s*[-–—]\s*(?P<b>{count_token()})\s*(?:{unit}\b\.?)?\s*'
        rf'(?:(?:{per})\s*(?P<per>{_basis()}))?\s*$',
        re.I,
    )

def count_range(text):
    """'2-4 per side' -> ([2, 4], 'side'): a printed range of counts; None when the text is not one."""
    match = isinstance(text, str) and _range_pattern().fullmatch(text.strip())
    if not match:
        return None
    low, high = printed_count(match['a']), printed_count(match['b'])
    if low is None or high is None or low > high:
        return None
    return [low, high], (norm(match['per']).strip(' .') if match['per'] else None) or None

@lru_cache(maxsize=None)
def _material_map():
    mapping = {}
    for canonical, aliases in field_names('material')['material_aliases'].items():
        for alias in [canonical, *aliases]:
            mapping[norm(alias)] = canonical
    return mapping

def canonical_material(text):
    if not isinstance(text, str):
        return text
    return _material_map().get(norm(text), norm(text))

@lru_cache(maxsize=None)
def material_kinds():
    """{general material: the specific materials it covers}, all canonical (field_names.json material_kinds)."""
    return {
        canonical_material(kind): frozenset(canonical_material(m) for m in materials)
        for kind, materials in field_names('material').get('material_kinds', {}).items()
    }

def not_article_values():
    """Names of columns that hold no value of the article (the page a table points to)."""
    return frozenset(_rules().get('not_article_values', ()))

# dashes, and the slash or brackets between them
NOTHING = re.compile(r'[-\u2010-\u2015\u2212_/()\s]*')

def is_blank(value):
    """A value printing nothing: dashes only, of any number and kind ('-', '----', '- / -'), or a word saying so
    ('n/a': scope_rules.json blank_values)."""
    if not isinstance(value, str):
        return False
    return NOTHING.fullmatch(value) is not None or ' '.join(value.split()).casefold() in _blank_values()

@lru_cache(maxsize=None)
def _blank_values():
    return frozenset(v.casefold() for v in _rules().get('blank_values', ()))

def applicability_marks():
    """The marks of a compatibility matrix: field_names.json applicability_marks."""
    return frozenset(m.casefold() for m in field_names('applicability').get('applicability_marks', ()))

def component_names():
    """Names under which the articles a composite article is made of are recorded."""
    return frozenset(_rules().get('component_names', ()))

def added_up_names():
    """Names whose values add up, a note of each page beside the others: never a conflict."""
    return frozenset(_rules().get('added_up_names', ()))

@lru_cache(maxsize=None)
def _boilerplate():
    return re.compile('|'.join(_rules()['boilerplate_question_patterns']), re.I)

def boilerplate(message):
    return isinstance(message, str) and _boilerplate().search(message) is not None
