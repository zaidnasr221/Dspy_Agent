"""Printed angles (knowledge/printed_angle.json): an angle is never a length, so it has its own reading.

An angle as a key: (degrees,) or (min, max). Several angles printed together ('90°, 135°') are read one by
one; a decimal comma ('22,5°') stays one number.
"""

import re

from facade_dspy.knowledge.numbers import NUMBER, alternatives, printed_number
from facade_dspy.knowledge.rules import knowledge

PRINTED = knowledge('printed_angle')
ANGLE_PROPERTIES = tuple(PRINTED['angle_properties'])
BESIDE_SHAPE = tuple(PRINTED['beside_shape'])
IN_NAME = tuple(PRINTED['in_name'])
_MARKER = alternatives(PRINTED['degree_markers'])
_ONE = re.compile(
    rf'\s*({NUMBER})\s*(?:{_MARKER})?\s*(?:[-–—]|to)\s*({NUMBER})\s*(?:{_MARKER})?\s*|\s*({NUMBER})\s*(?:{_MARKER})?\s*',
    re.I,
)
# Several angles: ' | ', ';', '/', a comma followed by a space, or a comma right after a degree sign.
_SEPARATOR = re.compile(r'\s*(?:\||;|/|,(?=\s)|(?<=[°º˚]),)\s*')

def is_degree(unit):
    """A printed unit of an angle (or none)."""
    return not (unit or '').strip() or re.fullmatch(rf'(?:{_MARKER})', unit.strip(), re.I) is not None

def angle_key(value, unit=None):
    """One printed angle as (degrees,) or (min, max); None when it is not one angle."""
    if not is_degree(unit) or value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return (float(value),)
    if isinstance(value, list):
        if len(value) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
            return tuple(sorted(float(v) for v in value))
        return None
    found = _ONE.fullmatch(str(value))
    if not found:
        return None
    if found[3] is not None:
        return (float(printed_number(found[3])),)
    return tuple(sorted(float(printed_number(n)) for n in found.group(1, 2)))

def angle_values(fact):
    """(key, text) of each angle a fact prints: its one angle, or each of the angles printed together."""
    if not fact or fact.get('value') is None:
        return []
    if (key := angle_key(fact['value'], fact.get('unit'))) is not None:
        return [(key, angle_text(key, fact.get('bound')))]
    value = fact['value']
    if not isinstance(value, str):
        return []
    parts = [part for part in _SEPARATOR.split(value.strip()) if part]
    keys = [angle_key(part, fact.get('unit')) for part in parts]
    return [(key, angle_text(key)) for key in keys] if len(parts) > 1 and all(keys) else []

def angle_text(key, bound=None):
    """An angle as text, with its printed limit: 'min 90°', '0-15°'."""
    limit = {'minimum': 'min ', 'min': 'min ', 'maximum': 'max ', 'max': 'max '}.get(bound or '', '')
    return limit + '-'.join(f'{n:g}' for n in key) + '°'

def angle_fact(key, bound=None, **extra):
    """An angle key as a fact in degrees; a range is an interval."""
    return dict(
        value=list(key) if len(key) == 2 else key[0], unit='°', bound='interval' if len(key) == 2 else bound, **extra
    )
