"""Canonical comparison keys for printed length facts."""

import re
from facade_dspy.knowledge.rules import knowledge
from facade_dspy.knowledge.numbers import NUMBER, alternatives, length_units, parse_length

_SIZES = knowledge('printed_size')
# Every field holding a printed length (knowledge/printed_size.json): compared and published in mm (rule 7/8).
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
        return tuple(result[0] for result in parsed), 'mm'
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
