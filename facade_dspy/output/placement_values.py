"""Published values of the article table: numbers in mm or [min, max], printed rules as text, and the
placement of each table row. Shared by the article table (which values it carries) and the deliverables."""

import json
import re

from facade_dspy.knowledge.numbers import parse_length
from facade_dspy.knowledge.fields import PLACEMENT_FIELDS

BOUND = {'minimum': 'min ', 'min': 'min ', 'maximum': 'max ', 'max': 'max ', 'approx': 'approx '}
RANGE = re.compile(r'(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?')
UNRESOLVED_OFFSET = ' + offset not printed'  # an internal rule; never published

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
    text = BOUND.get(fact.get('bound'), '') + text + (' ' + fact['unit'] if fact.get('unit') else '')
    return text + (f" ({fact['condition']})" if fact.get('condition') else '')

def _mm(value):
    """A number of the deliverable in mm: positive, whole numbers without '.0'."""
    value = abs(value)
    return int(value) if float(value).is_integer() else round(value, 3)

def _range(low, high):
    """One printed value: a number, or [min, max] with a missing limit null ('max 300' is [null, 300])."""
    low, high = (None if x is None else _mm(x) for x in (low, high))
    return low if low == high else [low, high]

def _value(fact):
    """A size or spacing as found (engineer): a number in mm or [min, max]. A rule ('d', 'L - 92'), an
    approximate value or a value printed with its condition stays text as printed."""
    if not fact or fact.get('value') is None:
        return None
    bound = BOUND.get(fact.get('bound'), '').strip()
    values = fact['value'] if isinstance(fact['value'], list) else [fact['value']]
    unit = (fact.get('unit') or '').strip().lower()
    span = isinstance(fact['value'], str) and RANGE.fullmatch(fact['value'].strip())
    if span:  # a range printed as one text, '12-15 mm', is [12, 15]
        values, unit = [span[1], span[2]], (span[3] or unit).lower()
    parsed = [
        parse_length(str(v).strip().lstrip('Øø⌀').strip(), unit or None)
        for v in (abs(v) if isinstance(v, (int, float)) else v for v in values)
    ]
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

def _pair(value):
    """A published value as an E/C range [min, max]: 130 is [130, 130], a rule 'd/2' is ['d/2', 'd/2']."""
    if value is None or isinstance(value, list):
        return value
    return [value, value]

def _edge(row):
    """End-to-centre (E/C) per rail end, the printed offset added (#117, #179), always a range [min, max]:
    {"x0": [100, 150], "x1": [100, "d/2"]}. A limit is a number in mm or a printed rule; a missing limit is
    null; an approximate value is its number. An end printed alone holds for the other end too (engineer)."""
    numbers, rules = row.get('edge_spacing') or {}, row.get('edge_spacing_rule') or {}
    ends = {}
    for end in ('x0', 'x1'):
        low, high = numbers.get(end) or (None, None)
        rule_low, rule_high = (
            None if r is None or UNRESOLVED_OFFSET in r else r for r in rules.get(end) or (None, None)
        )
        low, high = (low if low is not None else rule_low), (high if high is not None else rule_high)
        ends[end] = None if low is None and high is None else [_limit(low), _limit(high)]
    if ends['x0'] is None and ends['x1'] is None:
        return None
    return {end: ends[end] if ends[end] is not None else ends['x1' if end == 'x0' else 'x0'] for end in ends}

def _quantity(value, bound, per):
    """A printed count and its basis ('2' per 'transom'); a rule or an approximate count stays text."""
    if value is None or isinstance(value, str) or bound == 'approx':
        return (None if value is None else BOUND.get(bound, '') + _number(value)), per
    if isinstance(value, list):  # a printed range of counts ('2-4 per side'): [min, max]
        return _range(*value), per
    return _range(*{'min': (value, None), 'max': (None, value)}.get(BOUND.get(bound, '').strip(), (value,) * 2)), per

def placement(row, details=None):
    """The published placement of an article-table row: page, detail, rail, condition and its values."""
    if row.get('printed') is not None:  # a value printed with no rail: already in its published form
        return _empty(rail=row['rail'], condition=row['condition'], **row['printed'])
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
    page, detail = (details or {}).get(row.get('detail_id') or object(), (None, None))
    return dict(page=page, detail=detail, rail=row.get('rail'), condition=row.get('condition'), **values)

def _empty(**values):
    fields = (
        'page',
        'detail',
        'rail',
        'condition',
        'edge_spacing',
        'spacing',
        'quantity',
        'quantity_basis',
    )
    return {f: values.get(f) for f in fields}

def _same(left, right):
    return ' '.join((left or '').casefold().split()) == ' '.join((right or '').casefold().split())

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
    return ' '.join(text.casefold().split())

def printed_values(article, placements):
    """{condition: values} of the article's printed values no placement carries - printed with no rail, or
    with a rail scope no rail row takes ('each side') - each a placement of its own under its printed condition."""
    shown = {json.dumps(p[f]) for p in placements for f in PLACEMENT_FIELDS}
    extra = {}
    printed_facts = [
        (f, fact) for f in PLACEMENT_FIELDS for fact in [article.get(f), *(article.get('places') or {}).get(f, [])]
    ]
    for f, fact in printed_facts:
        fact = fact or {}
        condition = fact.get('condition')
        if fact.get('value') is None:
            continue
        values = {}
        if f == 'quantity':
            values['quantity'], values['quantity_basis'] = _quantity(fact['value'], fact.get('bound'), fact.get('per'))
        else:
            if f == 'edge_spacing':  # no end printed: both ends; always a range, an approximate value its number
                value = _pair(
                    _value(
                        dict(fact, condition=None, bound=None if fact.get('bound') == 'approx' else fact.get('bound'))
                    )
                )
                values[f] = {'x0': value, 'x1': value}
            else:
                values[f] = _value(dict(fact, condition=None))
        if json.dumps(values[f]) in shown:  # already carried by a placement
            continue
        # values of one page joined 'a | b': not again when each is a placement's under this condition already
        if isinstance(values[f], str) and ' | ' in values[f]:
            placed = {_part(f, p) for p in placements if p[f] is not None and _same(p['condition'], condition)}
            if all(' '.join(part.casefold().split()) in placed for part in values[f].split(' | ')):
                continue
        # A placement under this condition already carries the field; a printed count beside a printed rule
        # ('min 2 per side' and 'As per toggle distribution') is a value of its own.
        if condition and any(
            p[f] is not None
            and isinstance(p[f], str) == isinstance(values[f], str)
            and _same(p['condition'], condition)
            for p in placements
        ):
            continue
        for name, value in values.items():
            extra.setdefault(condition, {}).setdefault(name, value)
    return extra
