"""The edge_spacing calculation (the catalogue's base length unit: output/units.py).

Applied after reading, when the outputs are built, so it is kept out of knowledge/ (whose files are part of
every stage's reading contract): changing it re-exports a run without reading it again."""

from cwc_catalogue.knowledge.numbers import length_pattern, parse_length

def edge_to_centre(value, unit, reference):
    """The edge_spacing calculation: end-to-centre (E/C) distance in mm for one printed value.

    edge_spacing is measured from a rail end (x0 or x1) to the centre of the nearest piece. When the
    catalogue measures it to a dimension line, the printed offset of that line is added with its sign
    (positive inward, negative outward). Value and offset are each converted to mm from their own unit;
    an offset without a unit of its own takes the value's unit. The inputs keep their signs; only the
    result takes its absolute value, since a negative E/C is illogical (an engineering decision); it is
    published positive with no mark. Returns dict(value=mm, offset_applied), or None when it cannot be
    resolved: no or unknown unit, or a dimension line without its offset."""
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
    )

def as_printed(reference):
    """A dimension line with no offset printed on its side is measured as printed: its offset is 0 and the
    printed value is the E/C (engineer)."""
    reference = reference or {}
    if reference.get('measured_from') == 'dimension_line' and type(reference.get('offset')) not in (int, float):
        return dict(reference, offset=0)
    return reference

def edge_limits(values, unit, reference):
    """edge_to_centre for every limit of one printed value (a number, or an interval's two limits), lowest
    first. None when a limit cannot be resolved. A negative limit takes its absolute value like any result
    (#179: abs on the output, no question), so the limits are re-ordered after it."""
    results = [edge_to_centre(v, unit, reference) for v in values]
    if any(r is None for r in results):
        return None
    return sorted(results, key=lambda r: r['value'])

def _embedded_unit(value):
    match = length_pattern()[0].fullmatch(str(value))
    return bool(match and match['unit'])

def edge_ends(reference):
    """The rail ends an edge_spacing value applies to: the printed one, or both when none is shown."""
    end = (reference or {}).get('rail_end')
    return [end] if end else ['x0', 'x1']
