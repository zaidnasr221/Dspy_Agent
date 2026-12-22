"""Published values of the article table: numbers in mm or [min, max], printed rules as text, and the
placement of each table row. Shared by the article table (which values it carries) and the deliverables."""

import json
import re

from cwc_catalogue.postprocess.edge_spacing import edge_ends
from cwc_catalogue.knowledge.numbers import bound_prefix, parse_length
from cwc_catalogue.knowledge.fields import PLACEMENT_FIELDS

RANGE = re.compile(r'(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?')

def _number(value):
    """A number of the deliverable: always positive (#179); signed values are used only inside a calculation.
    A mark read as true / false (a table tick) is 'yes' / 'no'."""
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, (int, float)):
        value = abs(value)
    elif isinstance(value, str) and re.fullmatch(r'-\s*\d+(?:\.\d+)?', value.strip()):  # a bare printed '-12'
        value = value.strip().lstrip('-').strip()
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)

def _text(fact):
    """A value as printed: number(s) with unit and bound, or a rule; its printed condition in brackets."""
    if not fact or fact.get('value') is None:
        return None
    value = fact['value']
    text = '-'.join(map(_number, value)) if isinstance(value, list) else _number(value)
    text = bound_prefix(fact.get('bound')) + text + (' ' + fact['unit'] if fact.get('unit') else '')
    return text + (f" ({fact['condition']})" if fact.get('condition') else '')

def _mm(value):
    """A number of the deliverable in mm: positive, whole numbers without '.0'."""
    value = abs(value)
    return int(value) if float(value).is_integer() else round(value, 3)

def _range(low, high):
    """One printed value: a number, or [min, max] with a missing limit null ('max 300' is [null, 300]); a range
    printed high to low ('15-12') is the same range."""
    low, high = (None if x is None else _mm(x) for x in (low, high))
    if None not in (low, high):
        low, high = sorted((low, high))
    return low if low == high else [low, high]

def _value(fact):
    """A size or spacing as found (engineer): a number in mm or [min, max]. A rule ('d', 'L - 92'), an
    approximate value or a value printed with its condition stays text as printed."""
    if not fact or fact.get('value') is None:
        return None
    bound = bound_prefix(fact.get('bound')).strip()
    values = fact['value'] if isinstance(fact['value'], list) else [fact['value']]
    unit = (fact.get('unit') or '').strip().lower()
    span = isinstance(fact['value'], str) and RANGE.fullmatch(fact['value'].strip())
    if span:  # a range printed as one text, '12-15 mm', is [12, 15]
        values, unit = [span[1], span[2]], (span[3] or unit).lower()
    parsed = [
        parse_length(str(v).strip().lstrip('Øø⌀').strip(), unit or None)
        for v in (abs(v) if isinstance(v, (int, float)) else v for v in values)
    ]
    if not bound and len(parsed) == 1 and parsed[0] and parsed[0][1]:  # a limit printed in the text: 'max 300 mm'
        bound = bound_prefix(parsed[0][1]).strip()
    if fact.get('condition') or bound == 'approx' or len(values) > 2 or any(p is None for p in parsed):
        return _text(fact)
    if len(parsed) == 2:
        return _range(parsed[0][0], parsed[1][0])
    return _range(*{'min': (parsed[0][0], None), 'max': (None, parsed[0][0])}.get(bound, (parsed[0][0],) * 2))

def _limit(value):
    """One limit of an E/C range: a number in mm, or a printed rule without a zero offset ('d/2 + 0' is 'd/2')."""
    if value is None or not isinstance(value, str):
        return None if value is None else _mm(value)
    return re.sub(r'\s*[+-]\s*0(?:\.0+)?(?:\s*mm)?$', '', value).strip()

def _edge(row):
    """End-to-centre (E/C) per rail end, the printed offset added (#117, #179), always a range [min, max]:
    {"x0": [100, 150], "x1": [100, "d/2"]}. A limit is a number in mm or a printed rule; a missing limit is
    null; an approximate value is its number. An end printed alone holds for the other end too (engineer)."""
    numbers, rules = row.get('edge_spacing') or {}, row.get('edge_spacing_rule') or {}
    ends = {}
    for end in ('x0', 'x1'):
        low, high = numbers.get(end) or (None, None)
        rule_low, rule_high = rules.get(end) or (None, None)
        low, high = (low if low is not None else rule_low), (high if high is not None else rule_high)
        ends[end] = None if low is None and high is None else [_limit(low), _limit(high)]
    if ends['x0'] is None and ends['x1'] is None:
        return None
    return {end: ends[end] if ends[end] is not None else ends['x1' if end == 'x0' else 'x0'] for end in ends}

def _quantity(value, bound, per):
    """A printed count and its basis ('2' per 'transom'); a rule or an approximate count stays text."""
    if value is None or isinstance(value, str) or bound == 'approx':
        return (None if value is None else bound_prefix(bound) + _number(value)), per
    if isinstance(value, list):  # a printed range of counts ('2-4 per side'): [min, max]
        return _range(*value), per
    return _range(*{'min': (value, None), 'max': (None, value)}.get(bound_prefix(bound).strip(), (value,) * 2)), per

def placement(row):
    """The published placement of an article-table rail row: its rail, condition and values (computed once, by the
    article table; the deliverables add its page and detail)."""
    spacing = row.get('spacing_rule')
    if row.get('spacing') is not None:
        spacing = _value(dict(value=row['spacing'], unit='mm', bound=row.get('spacing_bound')))
    quantity, basis = None, None  # a printed quantity rule is the article's other.quantity_rule, not a count
    if row.get('quantity') is not None:
        quantity, basis = _quantity(row['quantity'], row.get('quantity_bound'), row.get('quantity_per'))
    values = dict(
        edge_spacing=_edge(row),
        spacing=spacing,  # the printed repeat span ('n.d') is read but not published (engineer: not needed)
        quantity=quantity,
        quantity_basis=basis,
    )
    if not any(v is not None for v in values.values()):
        return None
    return dict(rail=row.get('rail'), condition=row.get('condition'), **values)

def _empty(**values):
    fields = ('rail', 'condition', 'edge_spacing', 'spacing', 'quantity', 'quantity_basis')
    return {f: values.get(f) for f in fields}

def _words(text):
    """A text compared whatever its letter case and spacing (the deliverables are lowercase)."""
    return ' '.join((text or '').casefold().split())

def spacing_text(value):
    """One published spacing as text: '300 mm', 'max 300 mm', '300-400 mm', or a printed rule."""
    if isinstance(value, list):
        low, high = value
        return (
            f'max {_number(high)} mm'
            if low is None
            else f'min {_number(low)} mm'
            if high is None
            else f'{_number(low)}-{_number(high)} mm'
        )
    return value if isinstance(value, str) else f'{_number(value)} mm'

def count_text(value):
    """One published count as text: 2, 'min 2', 'max 4', '2-4', or a printed rule."""
    if isinstance(value, list):
        low, high = value
        return (
            f'min {_number(low)}'
            if high is None
            else f'max {_number(high)}'
            if low is None
            else f'{_number(low)}-{_number(high)}'
        )
    return _number(value) if isinstance(value, (int, float)) else str(value)

def _part(field, placement):
    """A placement's value as a joined value prints it ('max 300 mm', '2 per side'), in lowercase."""
    value = placement[field]
    if field == 'quantity':
        basis = placement.get('quantity_basis')
        text = count_text(value) + (f' per {basis}' if basis else '')
    else:
        text = spacing_text(value) if field == 'spacing' else json.dumps(value)
    return _words(text)

def _printed(field, fact):
    """The published values of one printed fact: an edge at its printed rail end (both when none is printed),
    always a range; a count with what it is per."""
    if field == 'quantity':
        return dict(zip(('quantity', 'quantity_basis'), _quantity(fact['value'], fact.get('bound'), fact.get('per'))))
    if field != 'edge_spacing':
        return {field: _value(dict(fact, condition=None))}
    value = _value(dict(fact, condition=None, bound=None if fact.get('bound') == 'approx' else fact.get('bound')))
    value = value if value is None or isinstance(value, list) else [value, value]  # 130 is [130, 130], 'd/2' too
    ends = edge_ends(fact.get('edge_reference'))
    return {field: {end: value if end in ends else None for end in ('x0', 'x1')}}

def printed_values(article, placements):
    """The placements of the article's printed values no placement carries - printed with no rail, or with a
    rail scope no rail row takes ('each side') - one per printed condition."""
    shown = {json.dumps(p[f]) for p in placements for f in PLACEMENT_FIELDS}
    extra = {}
    for f in PLACEMENT_FIELDS:
        for fact in [article.get(f), *(article.get('places') or {}).get(f, [])]:
            if not fact or fact.get('value') is None:
                continue
            condition, values = fact.get('condition'), _printed(f, fact)
            value = values[f]
            here = [p for p in placements if p[f] is not None and _words(p['condition']) == _words(condition)]
            joined = isinstance(value, str) and ' | ' in value
            if (
                json.dumps(value) in shown  # already carried by a placement
                # values of one page joined 'a | b': not again when each is a placement's under this condition
                or joined
                and {_words(part) for part in value.split(' | ')} <= {_part(f, p) for p in here}
                # a placement under this condition carries the field already; a printed count beside a printed
                # rule ('min 2 per side' and 'As per toggle distribution') is a value of its own
                or condition
                and any(isinstance(p[f], str) == isinstance(value, str) for p in here)
            ):
                continue
            for name, field_value in values.items():
                extra.setdefault(condition, {}).setdefault(name, field_value)
    return [_empty(condition=condition, **values) for condition, values in extra.items()]
