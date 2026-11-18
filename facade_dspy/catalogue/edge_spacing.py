"""The one edge_spacing calculation (#179) and the catalogue's base length unit.

Applied after reading, when the outputs are built, so it is kept out of knowledge/ (whose files are part of
every stage's reading contract): changing it re-exports a run without reading it again."""

import re

from facade_dspy.knowledge.numbers import _length_pattern, alternatives, length_units, parse_length
from facade_dspy.knowledge.rules import knowledge


def edge_to_centre(value, unit, reference):
    """The one edge_spacing calculation (#179): end-to-centre (E/C) distance in mm for one printed value.

    edge_spacing is measured from a rail end (x0 or x1) to the centre of the nearest piece. When the
    catalogue measures it to a dimension line, the printed offset of that line is added with its sign
    (positive inward, negative outward). Value and offset are each converted to mm from their own unit;
    an offset without a unit of its own takes the value's unit. The inputs keep their signs; only the
    result takes its absolute value, since a negative E/C is illogical (engineering decision on #179).
    Returns dict(value=mm, offset_applied, abs_corrected) - abs_corrected is True when the result was
    negative, an error in the reading to review - or None when it cannot be resolved: no or unknown unit,
    or a dimension line without its offset."""
    reference = reference or {}
    if not (unit and unit.strip()) and not _embedded_unit(value):
        return None  # no printed unit: cannot be converted to mm
    parsed = parse_length(value, unit)
    if parsed is None:
        return None
    offset = 0.0
    if reference.get('measured_from') == 'dimension_line':
        raw = reference.get('offset')
        if type(raw) not in (int, float):
            return None
        magnitude = parse_length(abs(raw), reference.get('offset_unit') or unit)
        if magnitude is None:
            return None
        offset = magnitude[0] if raw >= 0 else -magnitude[0]
    total = round(parsed[0] + offset, 6)
    return dict(
        value=abs(total),
        offset_applied='none' if not offset else 'added' if offset > 0 else 'subtracted',
        abs_corrected=total < 0,
    )


def edge_limits(values, unit, reference):
    """edge_to_centre for every limit of one printed value (a number, or an interval's two limits).
    None when a limit cannot be resolved, or when an interval has a negative limit: taking the absolute
    value of one limit would collapse or reorder the range (e.g. [-5, 5] -> [5, 5]), so it stays a question."""
    results = [edge_to_centre(v, unit, reference) for v in values]
    if any(r is None for r in results) or (len(results) > 1 and any(r['abs_corrected'] for r in results)):
        return None
    return results


def _embedded_unit(value):
    match = _length_pattern()[0].fullmatch(str(value))
    return bool(match and match['unit'])


def edge_ends(reference):
    """The rail ends an edge_spacing value applies to: the printed one, or both when none is shown (#179)."""
    end = (reference or {}).get('rail_end')
    return [end] if end else ['x0', 'x1']


def catalogue_unit(page_texts):
    """The catalogue's base length unit, read from a printed note such as "all dimensions in mm" on its first
    pages (knowledge/catalogue_unit.json); the configured default (mm) when none is printed.
    page_texts: {pdf_page: native text}. Returns (unit, pdf_page or None)."""
    config = knowledge('catalogue_unit')
    words = {name: unit for name, unit in config['unit_names'].items() if not name.startswith('_')}
    names = alternatives({unit for unit in length_units() if unit.isalpha()} | set(words))
    patterns = [
        re.compile(
            r'(?<!\w)' + r'\s*'.join(map(re.escape, marker.split('{unit}')[0].split())) + rf'\s*({names})(?!\w)',
            re.I,
        )
        for marker in config['markers']
    ]
    for page in sorted(p for p in page_texts if p <= config['pages']):
        for pattern in patterns:
            match = pattern.search(page_texts[page] or '')
            if match:
                unit = match[1].lower()
                return words.get(unit, unit), page
    return config['default'], None
