"""Generic engineering rules for catalogue extraction. One rule set for every manufacturer.

Covers literal article IDs, dimensions, article columns in tables, drawing references,
the controlled relationship vocabulary, and the identity keys used to scope components.
Model output is never trusted for these decisions; this module applies them afterwards.
"""

import json
import re
from collections import defaultdict
from functools import lru_cache
from cwc_catalogue.core.code_refs import PACKAGE_ROOT

KNOWLEDGE_DIR = PACKAGE_ROOT / 'knowledge'

@lru_cache(maxsize=None)
def knowledge(name):
    """Generic domain knowledge kept as data (cwc_catalogue/knowledge/<name>.json), never as code."""
    return json.loads((KNOWLEDGE_DIR / f'{name}.json').read_text(encoding='utf-8'))

def field_names(field):
    """The names and words one field is read by (knowledge/field_names.json); {} for a field with none."""
    return knowledge('field_names').get(field, {})

def column_aliases(names=None):
    """{name a column or a reading gave a field: that field}, from every field's column_names."""
    names = knowledge('field_names') if names is None else names
    return {
        n: field for field, entry in names.items() if isinstance(entry, dict) for n in entry.get('column_names', ())
    }

# Drawing/sheet numbers are not article IDs. Conventions live in knowledge/catalogue_conventions.json.
DRAWING_REFERENCE_PATTERNS = tuple(knowledge('catalogue_conventions')['drawing_reference_patterns'])
NON_ARTICLE_WORDS = '|'.join(re.escape(w) for w in knowledge('catalogue_conventions')['non_article_words'])

# A number printed in groups of three digits after a space: '12 345', '123 456', '12 345 678' (ADR 2.2).
SPACED_ID = r'(?:\d{1,3}(?:[  ]\d{3}){2,}|\d{2,3}[  ]?\d{3})'

ARTICLE_PATTERNS = (
    r'[A-Za-z][A-Za-z0-9_.-]{2,24}',  # EM070, ALU-50-123
    r'\d{1,3}[A-Za-z]{1,4}\d{1,6}',
    r'[A-Za-z][A-Za-z0-9_.-]*(?:[  ][A-Za-z0-9_.-]+){1,3}',  # ALU 1234
    SPACED_ID + r'(?:-\d+(?:\.\d+)?)?',  # spaced article IDs ('12 345', '123 456') with optional variant suffix
    r'\d{5,10}(?:-\d+(?:\.\d+)?)?',  # compact article IDs with optional variant suffix
    r'\d{5,10}[A-Z]',  # '12345678N': the letter is part of the number ('12000 N' is a force)
    r'\d{2,}(?:[.\-/]\d+){1,4}(?:[.\-][A-Za-z0-9-]+)?',  # 030.6400.--
)
TOOL_ARTICLE_PATTERNS = (r'\d{4}',)
TOOL_KIND_KEYWORDS = ('tool', 'jig')

# Ranges first, so '5 - 7 mm' is masked whole rather than leaving '5'.
MEASUREMENT_PATTERNS = (
    # a size 'a x b' or a screw size, never a number that only holds one ('A80X40X4' is an article number)
    r'(?:(?:M|ST) ?)?\d+(?:[.,]\d+)?(?:\s*[x×]\s*\d+(?:[.,]\d+)?)+(?:\s*mm)?',
    r'\d+(?:[.,]\d+)?\s*[-–]\s*\d+(?:[.,]\d+)?\s*(?:mm|cm|m)',
    r'\d+(?:[.,]\d+)?\s*(?:mm|cm|m|kg|°|deg)',
    r'\d{1,3}[.,]\d{1,2}',
)

# A column of article IDs, by its header: knowledge/field_names.json (profile_id).
ARTICLE_COLUMN_PATTERNS = tuple(knowledge('field_names')['profile_id']['column_patterns'])
ARTICLE_COLUMN_EXCLUDE_PATTERNS = tuple(knowledge('field_names')['profile_id']['column_exclude_patterns'])
# A column of something else, whatever its cells look like (a report's number, a color code).
OTHER_COLUMN = re.compile('|'.join(knowledge('field_names')['profile_id']['other_column_patterns']), re.I)
# A text that says what a part is for ('For shadow box infill') and names none.
PURPOSE = re.compile(rf"(?:{'|'.join(knowledge('field_names')['profile_id']['purpose_openings'])})\b", re.I)
# A header naming a kind of part ('Inner gasket'), in a reading made before the reader was asked (articles.part_column).
PART_NAME = re.compile(
    rf"(?<![^\W\d_])(?:{'|'.join(knowledge('field_names')['profile_id']['part_name_words'])})(?:e?s|\(s\))?(?![^\W\d_])",
    re.I,
)

# Most complete pattern first: a variant ID is never split into an ID plus a 'dimension'.
TABLE_ARTICLE_TOKEN_PATTERNS = (
    SPACED_ID + r'-\d+(?:\.\d+)?',
    r'\d{5,10}-\d+(?:\.\d+)?',
    r'\d{3,}(?:-\d{2,}){3,}',  # 123-45-678-90; three groups may be a date
    r'\d{3,}[.\-/]\d{3,}(?:[.\-/][0-9A-Za-z-]+)*',
    r'\d{1,3}[A-Za-z]{1,4}\d{1,6}',
    r'[A-Z]{1,4}\d{3,8}',
    SPACED_ID,
    r'\d{5,10}[A-Z]?',
)

# Two whole numbers of one length joined by a slash ('123456/123478'): two articles, not one number with a slash.
_JOINED = re.compile(r'(?<![\w./-])(\d{5,})/(\d{5,})(?![\w./-])')

# Things that are never components and never relationship endpoints.
NON_COMPONENT_KINDS = frozenset(
    {'drawing_reference', 'unresolved_reference', 'dimension', 'measurement', 'annotation', 'label', 'position', 'step'}
)

# Controlled relationship vocabulary: definition (shown to the model) and accepted synonyms.
PREDICATES = {
    'clamped_by': (
        'SOURCE is held by the pressure of TARGET pressed or screwed against it (a pressure plate or toggle on the '
        'glass edge); no groove or chamber of TARGET holds it.',
        ('clamped',),
    ),
    'moves_relative_to': ('SOURCE is explicitly allowed to move relative to TARGET in service.', ('movement',)),
    'fastened_by': (
        'SOURCE is held by fastener TARGET (screw, bolt, rivet, anchor); only when the part it is fixed into is not '
        'shown.',
        ('fixed_with', 'screwed_with', 'secured_by', 'fastened_with'),
    ),
    'fixed_to': (
        'SOURCE is attached to TARGET by a fastener (screw, bolt, rivet, anchor) drawn or printed, given in '
        'fastener_id. Without a fastener it is not fixed_to: use inserted_into, clipped_into, clamped_by or bonded_to.',
        ('attached_to', 'mounted_on', 'mounted_to', 'screwed_to', 'secured_to'),
    ),
    'inserted_into': (
        'SOURCE is pushed or slid into a groove, chamber, channel or slot of TARGET and held there by its shape, with '
        'no fastener (a gasket in its groove, an insert in a chamber).',
        ('fits_into', 'installed_in', 'inserted_in', 'slides_into', 'located_in'),
    ),
    'clipped_into': (
        'SOURCE snaps onto or into TARGET by a drawn clip, hook or barb that engages it, with no fastener.',
        ('clipped_to', 'snapped_into', 'clips_into'),
    ),
    'seals_against': ('Gasket/seal SOURCE presses against TARGET to seal.', ('sealed_against',)),
    'contacts': (
        'SOURCE and TARGET visibly touch along an interface; no function or attachment is implied.',
        ('touches',),
    ),
    'supports': (
        'SOURCE carries the weight of TARGET from below (a setting block under the glass, a bracket under a profile).',
        ('carries', 'bears'),
    ),
    'supported_by': ('SOURCE rests on TARGET, which carries its weight.', ('rests_on', 'sits_on', 'carried_by')),
    'bonded_to': (
        'SOURCE is glued, taped or structurally bonded (structural silicone) to TARGET.',
        ('glued_to', 'structurally_bonded_to'),
    ),
    'isolates': (
        'Thermal/electrical isolator SOURCE separates TARGET from another part.',
        ('thermally_separates', 'separates'),
    ),
    'spaces': ('Spacer SOURCE keeps TARGET panes or parts apart.', ('spacer_for',)),
    'other': (
        'An explicitly shown or specified relationship not covered above. Say exactly what connects the parts in '
        'relation_clarification.',
        (),
    ),
}
# The assembly relation each predicate gives (any other predicate gives 'other'): the model names only the predicate.
RELATION_OF = {
    **dict.fromkeys(('fixed_to', 'fastened_by'), 'fixed'),
    **dict.fromkeys(('inserted_into', 'clipped_into'), 'insertion'),
    **dict.fromkeys(('supports', 'supported_by'), 'supported'),
    **{'clamped_by': 'clamped', 'bonded_to': 'bonded', 'moves_relative_to': 'movement', 'seals_against': 'sealed'},
}
OBSERVED_BASES = ('explicit_text', 'drawing_reading')
SCOPE_TOLERANCE = 0.02
LEGAL_SUFFIXES = r'(?:llc|l\.l\.c\.|ltd\.?|limited|inc\.?|co\.?|company|corp\.?|gmbh|ag|s\.a\.|w\.l\.l\.?|plc)'

def _bounded(pattern):
    """Not inside a longer token, and not the start of a decimal or variant continuation."""
    return r'(?<![A-Za-z0-9.\-])(?:' + pattern + r')(?![A-Za-z0-9]|[.\-/]\d)'

def _fullmatch_any(patterns, value, flags=0):
    return any(re.fullmatch(p, value, flags) for p in patterns)

_SPACES = re.compile(r'\s+')

def norm(text):
    if isinstance(text, str):
        return _norm(text)
    return _SPACES.sub(' ', str(text).replace('\u00a0', ' ')).strip().casefold()

@lru_cache(maxsize=65536)  # the same names and cells are compared many times while a catalogue is published
def _norm(text):
    return _SPACES.sub(' ', text.replace('\u00a0', ' ')).strip().casefold()

def identity_keys(identity):
    """Brand/system keys for component scope: case, spacing and legal-form suffixes do not split a scope."""
    identity = identity or {}
    brand, system = identity.get('manufacturer_brand'), identity.get('system_id')
    brand_key = re.sub(r'(?:[ ,]+' + LEGAL_SUFFIXES + r')+$', '', norm(brand)).strip() if brand else None
    system_key = re.sub(r'\s+', '', norm(system)) if system else None
    return brand_key or None, system_key or None

def drawing_reference(value):
    return bool(value) and any(re.match(p + r'(?:\b|$)', value.strip(), re.I) for p in DRAWING_REFERENCE_PATTERNS)

# A footnote mark is part of the article ID ('A100*' is another profile than 'A100'); it is ignored
# only when checking that a value looks like an article ID.
FOOTNOTE_MARKS = '*†‡'

def article_key(value):
    """Registry key for a literal article ID; callers keep the literal text separately.

    Outer whitespace removed, inner spacing normalised, and spaces between digit groups
    dropped so equivalent printed spellings resolve to one component. A footnote mark stays:
    a marked ID names a different profile.
    """
    text = re.sub(r'[  ]+', ' ', str(value).strip())
    return re.sub(r'(?<=\d) (?=\d)', '', text)

def measurement(value):
    return bool(value) and _fullmatch_any(MEASUREMENT_PATTERNS, value.strip(), re.I)

def contains_measurement(value):
    """A free-standing dimension inside the text ('Isolator 11.4mm'); a variant suffix ('-11.5') is not one."""
    return any(
        re.search(r'(?<![A-Za-z0-9.\-])(?:' + p + r')(?![A-Za-z0-9])', value, re.I) for p in MEASUREMENT_PATTERNS
    )

def _patterns():
    """The patterns the article tests below read: part of their cache key, so a changed pattern is never served
    a result made with another."""
    constants = (
        DRAWING_REFERENCE_PATTERNS,
        MEASUREMENT_PATTERNS,
        NON_ARTICLE_WORDS,
        NON_COMPONENT_KINDS,
        TOOL_KIND_KEYWORDS,
        TOOL_ARTICLE_PATTERNS,
        ARTICLE_PATTERNS,
        TABLE_ARTICLE_TOKEN_PATTERNS,
        ARTICLE_COLUMN_PATTERNS,
        ARTICLE_COLUMN_EXCLUDE_PATTERNS,
    )
    return tuple(tuple(c) if isinstance(c, list) else frozenset(c) if isinstance(c, set) else c for c in constants)

def literal_article(value, kind=''):
    """True when the value is a literal component article ID (not a dimension, drawing ref or word)."""
    if not isinstance(value, str) or not isinstance(kind or '', str):
        return _literal_article(value, kind)
    return _literal_article_cached(value, kind or '', _patterns())

@lru_cache(maxsize=65536)
def _literal_article_cached(value, kind, patterns):
    return _literal_article(value, kind)

def _literal_article(value, kind=''):
    if not value or not value.strip():
        return False
    text = re.sub(r'[  ]+', ' ', value.strip().strip(FOOTNOTE_MARKS).strip())
    if (kind or '').strip().casefold() in NON_COMPONENT_KINDS:
        return False
    if not re.search(r'\d', text) or drawing_reference(text) or measurement(text) or contains_measurement(text):
        return False
    # a value ('1234.5'); not a number set in groups ('030.6400') nor a long one with its variant ('123456.10')
    if re.fullmatch(r'\d+[.,]\d|\d{1,4}[.,]\d{2}', text):
        return False
    if not re.search(r'[A-Za-z]|\d{3}', text):  # a letter or three digits in a row: '45-45', '6-7', '2/2' are not IDs
        return False
    if re.match(rf'(?i)(?:{NON_ARTICLE_WORDS})\.?\s+\d', text):  # 'POSITION 1', 'Detail 3': a step or a drawing
        return False
    if any(k in (kind or '').casefold() for k in TOOL_KIND_KEYWORDS) and _fullmatch_any(TOOL_ARTICLE_PATTERNS, text):
        return True
    return _fullmatch_any(ARTICLE_PATTERNS, text)

def article_column(header):
    header = header or ''
    if not isinstance(header, str):
        return _article_column(header)
    return _article_column_cached(header, _patterns())

@lru_cache(maxsize=4096)
def _article_column_cached(header, patterns):
    return _article_column(header)

def _article_column(header):
    return any(re.search(p, header, re.I) for p in ARTICLE_COLUMN_PATTERNS) and not any(
        re.search(p, header, re.I) for p in ARTICLE_COLUMN_EXCLUDE_PATTERNS
    )

def table_articles(cell):
    """Literal IDs in an article-column cell, drawing references found there, and unmatched text with digits."""
    if not isinstance(cell, str):
        return _table_articles(cell)
    found, drawings, leftover = _table_articles_cached(cell, _patterns())
    return list(found), list(drawings), leftover  # fresh lists: a caller may change them

@lru_cache(maxsize=65536)  # a table's cells are read once per field of each part that prints them
def _table_articles_cached(cell, patterns):
    found, drawings, leftover = _table_articles(cell)
    return tuple(found), tuple(drawings), leftover

def _table_articles(cell):
    text = (cell or '').strip()
    if not text:
        return [], [], ''
    text = _JOINED.sub(lambda m: f'{m[1]} | {m[2]}' if len(m[1]) == len(m[2]) else m[0], text)
    # one ID filling the cell: 'A100', or letters, a space and digits ('K 485')
    if (not re.search(r'\s', text) or re.fullmatch(r'[A-Za-z]{1,4}[ \u00a0]\d{2,8}', text)) and literal_article(
        text, 'table_reference'
    ):
        return [re.sub(r'[  ]+', ' ', text)], [], ''
    found, drawings, rest = [], [], text
    for pattern in DRAWING_REFERENCE_PATTERNS:
        bounded = r'(?<![A-Za-z0-9])(?:' + pattern + r')(?![A-Za-z0-9])'
        for match in re.finditer(bounded, rest, re.I):
            if match.group(0) not in drawings:
                drawings.append(match.group(0))
        rest = re.sub(bounded, ' ', rest, flags=re.I)
    for pattern in TABLE_ARTICLE_TOKEN_PATTERNS:

        def take(match):
            token = re.sub(r'[  ]+', ' ', match.group(0).strip())
            if literal_article(token, 'table_reference'):
                if token not in found:
                    found.append(token)
                return ' '
            return match.group(0)

        rest = re.sub(_bounded(pattern + f'[{FOOTNOTE_MARKS}]*'), take, rest)  # 'A100*' keeps its mark (ADR 2.2)
    for pattern in MEASUREMENT_PATTERNS:
        rest = re.sub(r'(?<![A-Za-z0-9.])(?:' + pattern + r')(?![A-Za-z0-9])', ' ', rest, flags=re.I)
    leftover = re.sub(r'[\s,;/|+&()-]+', ' ', rest).strip()
    return found, drawings, leftover if re.search(r'\d', leftover) else ''

def canonical_predicate(predicate):
    text = re.sub(r'[\s-]+', '_', str(predicate or '').strip().casefold())
    for canonical, (_, synonyms) in PREDICATES.items():
        if text == canonical or text in synonyms:
            return canonical
    return None

def predicate_guide():
    """Prompt text: allowed predicates with direction and meaning."""
    # supported_by is supports read the other way: offered once, so the reader never picks a direction; a reply
    # that names it (or rests_on, sits_on) is still read
    return '\n'.join(f'- {name}: {d}' for name, (d, _) in PREDICATES.items() if name != 'supported_by')

def grounding_text(value):
    """Comparable form for checking that an ID appears in transcribed text (spacing/case-insensitive)."""
    return re.sub(r'[\s ]+', '', str(value or '')).casefold()

def grounded(article, texts):
    """Match a complete printed token while allowing spaces within an article ID."""
    needle = grounding_text(article)
    if not needle:
        return False
    token = r'[ \t\u00a0]*'.join(map(re.escape, needle))
    pattern = re.compile(r'(?<![A-Za-z0-9])(?<![A-Za-z0-9][./-])' + token + r'(?![A-Za-z0-9]|[./-][A-Za-z0-9])', re.I)
    return any(pattern.search(t) for t in texts)

def relation_key(relation):
    return relation['source'], relation['predicate'], relation['target']

def claim_id(index):
    return f'r{index + 1}'

def relation_verdicts(relations, verdicts):
    """Bind decisions to claim IDs: a verdict counts for the claim it names, when it names that claim's parts."""
    keys = {claim_id(i): relation_key(r) for i, r in enumerate(relations)}
    decisions = defaultdict(set)
    for verdict in verdicts:
        key = relation_key(verdict)
        ident = verdict.get('claim_id')
        if keys.get(ident) == key:
            decisions[ident].add(verdict['verdict'])
    return {
        ident: 'unsupported' if 'unsupported' in values else 'supported' if values == {'supported'} else 'uncertain'
        for ident, values in decisions.items()
    }

# ---------------------------------------------------------------------------------------------
# The routing of drawing types is a knowledge file; parts are never classified from their names.
def _profiles():
    return knowledge('system_profiles')

def label_words(text):
    """Comparable form of a printed label: lower case, single spaces."""
    return re.sub(r'[_\s]+', ' ', norm(text or ''))

def view_feeds(view_type):
    """Step 6 routing: 'article' for a single-article profile drawing or table (Article DB only),
    'assembly' for a view of articles put together (Assembly DB); None when the view is unknown."""
    return _profiles()['view_routing'].get(view_type or '')

# The kinds a reader gives a fastener (its 'kind' as read): a part is a fastener only by its kind.
FASTENER_KINDS = frozenset(
    'fastener screw bolt rivet anchor stud threaded_rod anchor_bolt blind_rivet self_tapping_screw machine_screw'.split()
)

def is_fastener(node):
    return norm(node.get('kind')).replace('-', '_').replace(' ', '_') in FASTENER_KINDS

def assembly_issues(relation, nodes):
    """Structural checks on one fixing/assembly relation; returns issue names (review, never deletion)."""
    issues = []
    path = [*(relation.get('passes_through') or []), *([relation['engages_in']] if relation.get('engages_in') else [])]
    fastener = relation.get('fastener_id')
    if RELATION_OF.get(canonical_predicate(relation.get('predicate'))) == 'fixed':
        endpoints = [nodes.get(relation.get('source')), nodes.get(relation.get('target'))]
        if not fastener and not any(n and is_fastener(n) for n in endpoints):
            issues.append('fixed_without_fastener')
    if fastener and fastener in nodes and not is_fastener(nodes[fastener]):
        issues.append('fastener_id_not_a_fastener')
    if fastener and fastener in path:
        issues.append('fastener_in_its_own_path')
    if len(path) != len(set(path)):
        issues.append('repeated_part_in_fastener_path')
    return issues
