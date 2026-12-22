"""Read printed numbers and length units without interpreting symbolic expressions."""

from decimal import Decimal, InvalidOperation
from functools import lru_cache
import re

NUMBER = r'[+\-−]?\d+(?:(?:,\d{3})+(?:\.\d+)?|(?:\.\d{3})+,\d+|[.,]\d+)?'

# A printed limit, as written before its value: 'min 5 mm', 'max 300', 'approx 2' (one spelling everywhere).
BOUND_WORDS = {'minimum': 'min', 'min': 'min', 'maximum': 'max', 'max': 'max', 'approx': 'approx'}

def bound_prefix(bound, approx=True):
    """'min ', 'max ' or 'approx ' for a printed limit; '' for none (or for approx when approx is False)."""
    word = BOUND_WORDS.get(bound or '')
    return f'{word} ' if word and (approx or word != 'approx') else ''

def printed_number(value):
    text = str(value).strip().replace('−', '-')
    if ',' in text:
        if '.' in text:
            decimal = ',' if text.rfind(',') > text.rfind('.') else '.'
            text = text.replace('.' if decimal == ',' else ',', '').replace(decimal, '.')
        elif re.fullmatch(r'[+-]?[1-9]\d*(?:,\d{3})+', text):  # '0,500' is a decimal comma, never thousands
            text = text.replace(',', '')
        else:
            text = text.replace(',', '.')
    return Decimal(text)

def notation():
    from cwc_catalogue.knowledge.rules import knowledge

    return knowledge('spacing_notation')

def alternatives(items):
    return '|'.join(re.escape(item) for item in sorted(items, key=len, reverse=True))

def length_units():
    return notation()['units']

@lru_cache(maxsize=1)
def length_pattern():
    config = notation()
    markers = {
        marker: bound
        for key, bound in [
            ('approximate_markers', 'approx'),
            ('minimum_markers', 'minimum'),
            ('maximum_markers', 'maximum'),
        ]
        for marker in config[key]
    }
    cue = alternatives(markers)
    units = alternatives(config['units'])
    return re.compile(
        rf'\s*(?:(?P<prefix>{cue})\s*)?(?P<number>{NUMBER})\s*'
        rf'(?P<unit>{units})?\s*(?P<suffix>{cue})?\s*',
        re.I,
    ), markers

def parse_length(value, unit=None):
    """Return (millimetres, printed bound); reject trailing non-length text."""
    pattern, markers = length_pattern()
    match = pattern.fullmatch(str(value))
    if match is None:
        return None
    embedded = (match['unit'] or '').lower()
    unit = (unit or embedded or 'mm').strip().lower()
    units = length_units()
    if unit not in units or (embedded and units[embedded] != units[unit]):
        return None
    bound = markers.get((match['prefix'] or match['suffix'] or '').lower())
    try:
        return float(printed_number(match['number']) * Decimal(str(units[unit]))), bound
    except InvalidOperation:
        return None

def count_token():
    return rf"(?:\d+(?:,\d{{3}})*|{alternatives(notation()['number_words'])})"

def printed_count(token):
    text = token.strip().casefold()
    if re.fullmatch(r'\d+(?:,\d{3})*', text):
        return int(printed_number(text))
    return notation()['number_words'].get(text)

def names_spacing(text):
    """The text prints a spacing, edge-distance, bound or count word of spacing_notation.json."""
    config = notation()
    words = [
        m
        for key in ('spacing', 'edge', 'both_ends', 'per_side', 'minimum', 'maximum')
        for m in config[key + '_markers']
    ]
    counts = [re.escape(m).replace(re.escape('{n}'), r'\d+') for m in config['count_markers']]
    return bool(re.search(rf'(?<!\w)(?:{alternatives(words)}|{"|".join(counts)})(?!\w)', text, re.I))

def cued_lengths(text):
    """Read explicit edge/spacing clauses in a composite printed value."""
    config = notation()
    units = alternatives(length_units())
    found = []
    for clause in re.split(r';|,(?!\d)', text):
        for key, field in [('edge_markers', 'edge_spacing'), ('spacing_markers', 'spacing')]:
            markers = config[key] + (config['both_ends_markers'] if field == 'edge_spacing' else [])
            pattern = r'(?<!\w)(?:' + alternatives(markers) + r')(?!\w)'
            cue = re.search(pattern, clause, re.I)
            if cue is None:
                continue
            matches = list(re.finditer(rf'(?<![\w.,]){NUMBER}\s*(?:{units})(?!\w)', clause, re.I))
            if len(matches) == 1:
                match = matches[0]
                tail = clause[match.end() :].strip()
                if tail and not re.search(pattern, tail, re.I):
                    continue
                parsed = parse_length(match[0])
                if parsed is None:
                    continue
                value, _ = parsed
                bound = next(
                    (
                        bound
                        for name, bound in [
                            ('approximate_markers', 'approx'),
                            ('maximum_markers', 'maximum'),
                            ('minimum_markers', 'minimum'),
                        ]
                        if re.search(r'(?<!\w)(?:' + alternatives(config[name]) + r')(?!\w)', clause, re.I)
                    ),
                    None,
                )
                found.append((field, value, bound))
            break
    return found
