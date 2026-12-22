"""The names a reading or a page gives: a part's printed name, and the one name of a size, an infill or any other value
kept in other. The size names themselves are knowledge (knowledge/field_names.json); here they are read once."""

import re

from cwc_catalogue.knowledge.rules import knowledge
from cwc_catalogue.postprocess.articles import field_name

def _role_text(row):
    """The name a table or profile sheet prints for the part: its description, else its printed role, else its
    label apart from the number ('Reducer 411406' is 'Reducer')."""
    description = ((row.get('other') or {}).get('description') or {}).get('value')
    role = row['profile_role'] if row['profile_role'] not in ('other', 'fixation_point') else None
    text = ' '.join(str(description or role or printed_name(row) or '').split())
    return text if re.search(r'[^\W\d_]{3}', text) else None

# read once: every size name below comes from knowledge/field_names.json (constraint, infill_constraint, depth)
_SIZES = {
    **knowledge('field_names')['constraint'],
    **knowledge('field_names')['infill_constraint'],
    **knowledge('field_names')['depth'],
}

SIZE_PROPERTIES = _SIZES['size_properties']

BESIDE_SHAPE = _SIZES['beside_shape']  # the size printed beside the drawn shape (reading.md)

IN_NAME = _SIZES['in_name']  # the size printed inside the printed name (reading.md)

SIZES = (*SIZE_PROPERTIES, *(n for n in BESIDE_SHAPE if n not in SIZE_PROPERTIES))

SIZE_WORDS = _SIZES['size_words']

WHOLE_PART_WORDS = {word for word, _ in SIZE_WORDS} | set(_SIZES['whole_part_words'])

PART_WORDS = set(_SIZES['part_words'])

INFILL_NAMES = tuple(_SIZES['infill_names'])

def other_name(text, role=None):
    """The name of a value read for an article (field_name), a size read under another name by its words
    (knowledge/field_names.json size_words): 'nominal_gasket_size' is nominal_size, 'section_height'
    printed_height, so it gives the constraint (engineer). A word naming a kind of part (part_words: 'gasket',
    'screw') is the article itself only when its printed name (role) holds it: a gasket's thickness printed on an
    adaptor's row is the gasket's, and keeps its name."""
    name = field_name(text)
    words = name.split('_')
    own = WHOLE_PART_WORDS | {w for w in PART_WORDS if w in (role or '').casefold()}
    if name in SIZES or name in IN_NAME or set(words) - own:  # a size of a piece, a part or a gap
        return name
    return next((size for word, size in SIZE_WORDS if word in words), name)

# the name a size was printed with, shown after it ('3 mm (thickness)'): words of size names only, never a condition
SIZE_NAME = re.compile(r'\s*\((?:%s)(?: (?:%s))*\)$' % (('|'.join(sorted(WHOLE_PART_WORDS | PART_WORDS)),) * 2), re.I)

def infill_name(name, fact=None):
    """A name for the infill (the glass or panel) the article is used with (field_names.json infill_names: the name
    starts with one), holding a number: 'infill_mm: 6'; 'infill_type: glass' names no thickness and stays in other."""
    if not str(name).casefold().startswith(INFILL_NAMES):
        return False
    return fact is None or any(ch.isdigit() for ch in str((fact or {}).get('value')))

def printed_name(article):
    """The name the catalogue prints for a part: its label without its article ID, sizes or notes
    ('Insert (A100), L=120mm' -> 'Insert'). None when the label is only its ID, or when the name
    was given by the reader to a drawn part that prints none ('role not printed')."""
    if (article.get('role_clarification') or '').startswith('role not printed'):
        return None
    head = re.split(r'[(,;]', article.get('label') or '', maxsplit=1)[0]
    if article.get('profile_id'):
        head = re.sub(r'(?<![\w.-])' + re.escape(article['profile_id']) + r'(?![\w.-])', ' ', head)
    head = ' '.join(head.split()).strip(' -:*†‡')
    return head if re.search(r'[^\W\d_]{3}', head) else None  # a size alone ('9 mm') is not a name
