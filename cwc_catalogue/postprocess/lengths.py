"""Canonical comparison keys for printed length facts."""

import re
from dataclasses import dataclass
from cwc_catalogue.knowledge.rules import knowledge
from cwc_catalogue.knowledge.numbers import NUMBER, alternatives, length_units, parse_length

_SIZES = {**knowledge('field_names')['constraint'], **knowledge('field_names')['lengths']}
# Every field holding a printed length (knowledge/field_names.json): compared and published in mm (rule 7/8).
LENGTH_FIELDS = {
    'printed_size',
    'depth',
    'edge_spacing',
    'spacing',
    *_SIZES['size_properties'],
    *_SIZES['beside_shape'],
    *_SIZES['length_properties'],
}
LENGTH = re.compile(rf'\s*({NUMBER})\s*[-–—]\s*({NUMBER})\s*({alternatives(length_units())})?\s*', re.I)
_SPAN = knowledge('spacing_notation')['repeat_span_patterns']
_SEPARATOR = '|'.join(map(re.escape, _SPAN['separators']))
_REPEAT_SPAN = re.compile(
    rf"(?:{_SPAN['multiplier']}\s*(?:{_SEPARATOR})\s*{_SPAN['symbol']}"
    + (rf"|[0-9]+{_SPAN['symbol']}" if _SPAN['numeric_multiplier_without_separator'] else '')
    + ')',
    re.I,
)

def is_repeat_span(value):
    return isinstance(value, str) and _REPEAT_SPAN.fullmatch(value.strip()) is not None

def length_key(value, unit=None):
    if isinstance(value, (list, tuple)):
        parts = value
        embedded = None
    else:
        direct = parse_length(value, unit)
        if direct is not None:
            return (direct[0],), 'mm'
        match = LENGTH.fullmatch(str(value))
        if not match:
            return None
        parts = [part for part in match.groups()[:2] if part is not None]
        embedded = match[3]
    parsed = [parse_length(part, embedded or unit) for part in parts]
    if all(result is not None for result in parsed):
        return tuple(sorted(result[0] for result in parsed)), 'mm'  # a range printed '9-7' is 7-9
    return None

def comparison_key(field, value, unit=None, bound=None):
    if field in LENGTH_FIELDS:
        key = length_key(value, unit)
        if key is not None:
            numbers, unit_mm = key
            default = "interval" if len(numbers) == 2 else "exact"
            parsed = parse_length(value, unit)
            return numbers, unit_mm, (parsed[1] if parsed else None) or bound or default
        return _text_key(value), unit, bound
    return _text_key(value), unit, bound

def _text_key(value):
    """'Black' and 'black ' are one printed value: the deliverables are lowercase."""
    return ' '.join(str(value).casefold().split())

@dataclass(frozen=True)
class Pair:
    """Two sizes printed for the two directions of a shape, each (mm,) or (min, max): width and height when the
    page names them (ordered), else as printed with their order unknown (kept smaller first, so 'a x b' and
    'b x a' are one)."""

    width: tuple
    height: tuple
    ordered: bool

_LABELS = {role: words for role, words in _SIZES['pair_labels'].items()}
_LABEL = '|'.join(re.escape(w) for words in _LABELS.values() for w in sorted(words, key=len, reverse=True))
_SIDE = rf'{NUMBER}(?:\s*[-–—]\s*{NUMBER})?'
_UNIT = alternatives(length_units())
_PAIR = re.compile(
    rf'\s*(?:({_LABEL})\s*[:=.]?\s*)?({_SIDE})\s*({_UNIT})?\s*[x×X*]\s*(?:({_LABEL})\s*[:=.]?\s*)?({_SIDE})\s*({_UNIT})?\s*',
    re.I,
)

def _role(word):
    return next((role for role, words in _LABELS.items() if (word or '').lower() in words), None)

def pair_key(value, unit=None):
    """Two sizes printed 'a x b' as a Pair in mm ('W 12 x H 8', '12 x 6-10 mm'); None when the value is not one."""
    found = _PAIR.fullmatch(value) if isinstance(value, str) else None
    if not found:
        return None
    first_label, first, first_unit, second_label, second, second_unit = found.groups()
    keys = [length_key(first, first_unit or second_unit or unit), length_key(second, second_unit or unit)]
    if None in keys:
        return None
    a, b = (key[0] for key in keys)
    roles = (_role(first_label), _role(second_label))
    if roles == ('width', 'height'):
        return Pair(a, b, True)
    if roles == ('height', 'width'):
        return Pair(b, a, True)
    return Pair(*sorted((a, b)), False)

def pair_text(pair):
    """A Pair as text: 'width 12 x height 6-10 mm', or 'a x b mm' when its order is unknown."""

    def side(key):
        return '-'.join(f'{n:g}' for n in key)

    if pair.ordered:
        return f'width {side(pair.width)} x height {side(pair.height)} mm'
    return f'{side(pair.width)} x {side(pair.height)} mm'
