"""Canonical comparison keys for printed length facts."""
import re
from facade_dspy.knowledge.rules import knowledge


LENGTH_FIELDS = {'printed_size', 'depth', 'edge_spacing', 'spacing'}
FACTORS = {'mm': 1, 'cm': 10, 'm': 1000}
NUMBER = r'[+-]?\d+(?:[.,]\d+)?'
LENGTH = re.compile(rf'\s*({NUMBER})(?:\s*[-–]\s*({NUMBER}))?\s*(mm|cm|m)?\s*', re.I)
_SPAN = knowledge('spacing_notation')['repeat_span_patterns']
_SEPARATOR = '|'.join(map(re.escape, _SPAN['separators']))
_REPEAT_SPAN = re.compile(
    rf"(?:{_SPAN['multiplier']}\s*(?:{_SEPARATOR})\s*{_SPAN['symbol']}"
    + (rf"|[0-9]+{_SPAN['symbol']}" if _SPAN['numeric_multiplier_without_separator'] else '') + ')',
    re.I,
)


def is_repeat_span(value):
    return isinstance(value, str) and _REPEAT_SPAN.fullmatch(value.strip()) is not None


def length_key(value, unit=None):
    if isinstance(value, (list, tuple)):
        parts = value
        embedded = None
    else:
        match = LENGTH.fullmatch(str(value))
        if not match:
            return None
        parts = [part for part in match.groups()[:2] if part is not None]
        embedded = match[3]
    unit = (unit or embedded or 'mm').strip().lower()
    if unit not in FACTORS or (embedded and embedded.lower() != unit):
        return None
    try:
        return tuple(float(str(part).replace(',', '.')) * FACTORS[unit] for part in parts), 'mm'
    except ValueError:
        return None


def comparison_key(field, value, unit=None, bound=None):
    if field in LENGTH_FIELDS:
        key = length_key(value, unit)
        if key is not None:
            numbers, unit_mm = key
            default = "interval" if len(numbers) == 2 else "exact"
            return numbers, unit_mm, bound or default
        return str(value), unit, bound
    return str(value), unit
