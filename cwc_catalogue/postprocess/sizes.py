"""The sizes and angles of an article: which printed size is its constraint, which angle its constraint_angle, and its
depth from a printed offset; two sizes of one shape (width and height) are kept together."""

import json
import re
from collections import defaultdict
from typing import NamedTuple

from cwc_catalogue.knowledge.numbers import bound_prefix, parse_length
from cwc_catalogue.knowledge.rules import knowledge
from cwc_catalogue.postprocess.angles import (
    ANGLE_PROPERTIES,
    BESIDE_SHAPE as ANGLE_BESIDE,
    IN_NAME as ANGLE_IN_NAME,
    angle_fact,
    angle_or_printed,
    angle_values,
)
from cwc_catalogue.postprocess.conflicts import find_conflict
from cwc_catalogue.postprocess.lengths import Pair, length_key, pair_key, pair_text
from cwc_catalogue.postprocess.names import BESIDE_SHAPE, IN_NAME, SIZES, SIZE_NAME, _SIZES
from cwc_catalogue.postprocess.source_order import DRAWING, TABLE, output_level, page_levels

def nonnumeric_depth(fact):
    """A depth that is not a printed size: a symbol or a rule ('L - 92'). A printed number, range ('6-7'),
    diameter ('Ø8'), two sizes ('12 x 8') or sizes of one page ('6 mm | 8 mm') is the article's size
    (_printed_constraint)."""
    if not fact or fact.get('value') is None:
        return False
    return not _page_sizes(fact)

def _pair_precision(fact):
    """How precisely a size reads: two sizes named width and height, then two sizes, ranges first; else none."""
    return _key_precision(_size_key(fact))

def _key_precision(key):
    if not isinstance(key, Pair):
        return (0, False, 0)
    return (1, key.ordered, sum(len(k) == 2 for k in (key.width, key.height)))

def _offset_depth(article, rows):
    """depth, when none is stated in print: 2 x |edge offset| (engineer), from the offsets printed with the
    article's edge values, in mm. A printed offset of 0 gives
    a depth of 0 (published with a question); no printed offset gives no depth. Different results keep the
    depth of the first source (table, profile sheet, detail, rest) and are a conflict; two from the same source
    level give no depth."""
    # a depth stated in print is used as it is, also when its readings disagree (left null with the question)
    if article.get('depth') or any(_names_depth(row.get('depth') or {}) for row, _ in rows):
        return
    depths = {}
    for row, output in sorted(rows, key=lambda pair: output_level(pair[1])):
        # the offset printed with the row's edge value or at another place of it (the other rail end)
        for edge in [row.get('edge_spacing') or {}, *(row.get('places') or {}).get('edge_spacing', [])]:
            reference = edge.get('edge_reference') or {}
            raw = reference.get('offset')
            if type(raw) not in (int, float):
                continue
            parsed = parse_length(abs(raw), reference.get('offset_unit') or edge.get('unit') or 'mm')
            if parsed is None:
                continue
            evidence = depths.setdefault(round(2 * parsed[0], 6), (output['page'], [], output_level(output)))[1]
            evidence.extend(e for e in edge.get('evidence', []) if e not in evidence)
    ranks = [rank for _, _, rank in depths.values()]
    if depths and ranks.count(ranks[0]) == 1:  # two depths from the same source level: none (engineer)
        value, (_, evidence, _) = next(iter(depths.items()))
        article['depth'] = dict(value=value, unit='mm', evidence=evidence)
        article['missing_information'] = [m for m in article['missing_information'] if m != 'depth']
    if len(depths) > 1:
        claims = [(dict(value=value, unit='mm'), page) for value, (page, _, _) in depths.items()]
        if conflict := find_conflict('depth', claims):
            article['conflicts'].append(conflict)

def _size_key(fact):
    """A printed length as (mm,) or (min, max) - '5', '6-7 mm', '5 – 7', [6, 7], 'Ø8' -, or two sizes printed for
    the two directions of a shape as a Pair ('12 x 8', 'W 12 x H 8'); None when the value is not a printed length."""
    if not fact or fact.get('value') is None:
        return None
    value = fact['value']
    if isinstance(value, str):  # a diameter is its size: 'Ø8' is 8 (engineer)
        value = SIZE_NAME.sub('', value.strip().lstrip('Øø⌀').strip())
    found = length_key(value, fact.get('unit'))
    if found is None:
        return pair_key(value, fact.get('unit'))
    if len(found[0]) > 2 or any(n < 0 for n in found[0]):
        return None
    return found[0]

def _page_sizes(fact):
    """(size key, size as printed) of one fact: its size, or each size of sizes printed on one page ('min 5 mm |
    8 mm'), each with its printed limit."""
    if (key := _size_key(fact)) is not None:
        return [(key, _pair_printed(key, fact) if isinstance(key, Pair) else _size_text(key, fact.get('bound')))]
    value = (fact or {}).get('value')
    if isinstance(value, str) and ' | ' in value:
        parts = [(_size_key(dict(fact, value=part)), part.strip()) for part in value.split(' | ')]
        return parts if all(key for key, _ in parts) else []
    return []

def _pair_printed(key, fact):
    """Two sizes as text: named width and height in one form, else as printed ('12 x 8 mm', their order unknown)."""
    if key.ordered or not isinstance(fact.get('value'), str):
        return pair_text(key)
    text = ' '.join(fact['value'].split())
    return text if re.search(r'[a-zA-Z]\s*$', text) else f'{text} mm'

def _size_text(key, bound=None):
    """A size as text, with its printed limit: 'min 5 mm', '6-7 mm'."""
    if isinstance(key, Pair):
        return pair_text(key)
    return bound_prefix(bound, approx=False) + '-'.join(f'{n:g}' for n in key) + ' mm'

def _size_fact(key, bound=None, **extra):
    """A size key ((value,) or (min, max) in mm) as a fact; a range is an interval. Two sizes (a Pair) are text."""
    if isinstance(key, Pair):
        return dict(value=pair_text(key), unit=None, bound=None, **extra)
    return dict(
        value=list(key) if len(key) == 2 else key[0], unit='mm', bound='interval' if len(key) == 2 else bound, **extra
    )

def _size_conflicts_once(article):
    """The same sizes read under several names (constraint, shape, shape_size) are one conflict."""

    def claimed(conflict):  # only the size fields: a spacing or a count conflict is never a size's
        if conflict['field'] not in ('constraint', 'depth', *SIZES):
            return None
        keys = [_size_key(dict(value=c['value'])) for c in conflict['claims']]
        return frozenset(keys) if all(keys) else None

    seen, kept = set(), []
    for conflict in sorted(article['conflicts'], key=lambda c: c['field'] != 'constraint'):
        if (keys := claimed(conflict)) is None or keys not in seen:
            kept.append(conflict)
        seen.add(keys)
    article['conflicts'] = [c for c in article['conflicts'] if c in kept]

def _names_depth(fact):
    """The printed text of the value names it a depth ('Depth 50 mm'), so it is a stated depth (engineer)."""
    words = '|'.join(map(re.escape, _SIZES['depth_markers']))
    texts = [e.get('text') or '' for e in fact.get('evidence') or []] + [fact.get('source_header') or '']
    return any(re.search(rf'(?<![^\W\d_])(?:{words})(?![^\W\d_])', t, re.I) for t in texts)

def _within(key, keys):
    """A size equal to one of keys, inside one of their ranges, or a range holding one of them: the same size as
    printed there (engineer: the table's 8 and a profile sheet's 7-9 agree)."""

    return any(_agree(key, k) for k in keys)

def _agree(a, b):
    """Two printed sizes are one: equal, or one inside the other's range. Two sizes (Pairs) agree direction by
    direction, either way round when the order of one is unknown; one size agrees with a Pair when it agrees with
    one of its two sizes (engineer)."""

    def one(x, y):
        return x == y or _close(x, y) or _inside(x, y) or _inside(y, x)

    if isinstance(a, Pair) and isinstance(b, Pair):
        same = one(a.width, b.width) and one(a.height, b.height)
        return same or (not (a.ordered and b.ordered) and one(a.width, b.height) and one(a.height, b.width))
    if isinstance(a, Pair) or isinstance(b, Pair):
        pair, size = (a, b) if isinstance(a, Pair) else (b, a)
        return one(size, pair.width) or one(size, pair.height)
    return one(a, b)

SAME_SIZE = float(knowledge('scope_rules')['same_size_mm'])

def _close(a, b):
    """Two sizes printed with another precision (19.49 and 19.5) are one size (scope_rules.json same_size_mm)."""
    return (
        isinstance(a, tuple)
        and isinstance(b, tuple)
        and not isinstance(a, Pair)
        and not isinstance(b, Pair)
        and len(a) == len(b)
        and all(abs(x - y) <= SAME_SIZE + 1e-6 for x, y in zip(a, b))
    )

def _one_size_each(entries):
    """Sizes printed with another precision are one: each takes the key of the first of them, best source first."""
    kept = []
    for size in sorted(entries, key=lambda s: s.rank):
        if not any(size.key == k or _close(size.key, k) for k in kept):
            kept.append(size.key)
    return [size._replace(key=next((k for k in kept if _close(size.key, k)), size.key)) for size in entries]

def _inside(a, b):
    """Size a lies in the range b (two Pairs are compared by _agree; a value kept as printed is in no range)."""
    if not isinstance(a, tuple) or not isinstance(b, tuple):
        return False
    return len(b) == 2 and all(b[0] <= n <= b[1] for n in a)

# Words beside a size that name no part: units, limits ('min 5 mm'), a diameter, an approximation.
_NOT_A_NAME = '|'.join(map(re.escape, _SIZES['not_a_name']))

def _in_name(fact):
    """The size is read from a printed name ('Inner glazing gasket (8mm)'), not printed alone: its printed text
    holds words besides the size. A table cell's text is its column header, and a linked fact's text is the
    pipeline's own, so neither is a name. Used only within one source that prints no size beside the shape
    (older readings, before reading.md named it printed_size)."""
    texts = [
        re.sub(rf'(?i)(?<![^\W\d_])(?:{_NOT_A_NAME})(?![^\W\d_])', '', e.get('text') or '')
        for e in fact.get('evidence') or []
        if e.get('kind') != 'table' and not str(e.get('text') or '').startswith('linked article')
    ]
    return any(re.search(r'[^\W\d_]{3}', t) for t in texts)

class Size(NamedTuple):
    """One size printed for an article, at one source level."""

    key: tuple  # (mm,) or (min, max)
    rank: int  # source level (source_order)
    pages: list  # the pages printing it at that level
    fact: dict
    beside: bool  # printed beside the drawn shape
    named: bool  # read from a printed name
    text: str  # as printed, with its limit ('min 5 mm')

def _printed_constraint(article, rows=()):
    """The size printed on the part that limits its use, as a number or [min, max]: a gasket's "5 mm", a range
    "6-7 mm", "Ø8", a bare size read as depth. A depth whose printed text names it a depth stays the depth
    (engineer); 2 x |edge offset| is used only when none is (_offset_depth). Size properties:
    knowledge/field_names.json; how the size is chosen: _printed_limit."""
    _shape_pair(article)
    _width_height(article)
    candidates = [(name, _printed_bound(value)) for name, value in article['other'].items() if name in SIZES]
    depth, sizes = article.get('depth'), ('constraint', *SIZES)
    # a depth printed as a depth ('Depth 50 mm') stays the depth, also when its readings disagree (left null)
    stated = _names_depth(depth) if depth else any(_names_depth(row.get('depth') or {}) for row, _ in rows)
    if depth is None and stated:
        pass
    elif not depth or not _names_depth(depth):  # a bare size read as depth is a size; a stated depth keeps 'a | b'
        if depth and _size_key(depth) is None and isinstance(depth.get('value'), str):  # sizes of one page, 'a | b'
            article['other'].setdefault('size', depth)  # kept as printed, never lost
        elif depth and _in_name(depth):  # a size read from the printed name: kept, if another one is taken
            article['other'].setdefault('size_in_name', depth)
        candidates.append(('depth', depth))
        article['depth'] = None
        sizes += ('depth',)  # its questions are the constraint's too; a stated depth keeps its own
    _printed_limit(article, rows, SIZE, candidates, sizes)

# the lengths a text lists ('Profile section; 50, 12.5'), not an angle ('10°')
LISTED_LENGTH = re.compile(r'(?<!\d)(?<!\d[.,])(\d+(?:[.,]\d+)?)(?!\d|[.,]\d|\s*°)')

def _shape_pair(article):
    """One named direction of the shape (printed_width, or printed_height) and a text beside the shape listing two
    sizes, one of them that one ('Profile section; 50, 12.5' beside width 50): the other is the other direction,
    so the constraint is the two sizes {"width", "height"} (engineer 2026-12-16: a constraint is one size or
    two). Joined by _width_height; a listing of three or more sizes gives no direction."""
    other = article['other']
    width, height = other.get('printed_width'), other.get('printed_height')
    if bool(width) == bool(height):
        return
    named = width or height
    key = _size_key(named)
    if not isinstance(key, tuple) or len(key) != 1:
        return
    found = set()
    for name in BESIDE_SHAPE:
        fact = other.get(name)
        if not fact or not isinstance(fact.get('value'), str) or fact is named:
            continue
        sizes = [float(m[1].replace(',', '.')) for m in LISTED_LENGTH.finditer(fact['value'])]
        if len(sizes) == 2 and any(_close((s,), key) for s in sizes):
            rest = [s for s in sizes if not _close((s,), key)] or sizes[1:]
            found.add(rest[0])
    if len(found) != 1:
        return
    pages = [e for e in named.get('evidence') or [] if e.get('page') is not None][:1]
    other['printed_height' if width else 'printed_width'] = dict(value=found.pop(), unit='mm', evidence=pages)

def _sizes_taken(article):
    """A size left in other that is the constraint, or inside its range, says nothing more: dropped (engineer
    2026-12-13: a nominal 6 mm beside the range 5-7 mm). Another size stays in other."""
    key = _size_key(article.get('constraint'))
    if key is None:
        return
    for name in [n for n in article['other'] if n in SIZES]:
        extra = article['other'][name]
        found = _size_key(extra)
        if extra.get('value') == article['constraint'].get('value') or found is not None and _agree(found, key):
            del article['other'][name]

def _printed_bound(fact):
    """A size whose text prints its limit ('max 300 mm', 'approx 5 mm') with no bound read: that bound."""
    value = (fact or {}).get('value')
    if not fact or fact.get('bound') or not isinstance(value, str):
        return fact
    found = parse_length(value.strip().lstrip('Øø⌀').strip(), fact.get('unit'))
    return dict(fact, bound=found[1]) if found and found[1] else fact

PAIRS = (
    ('printed_width', 'printed_height', 'printed_width_height'),
    ('width_in_name', 'height_in_name', 'width_height_in_name'),
)

def _width_height(article):
    """A width and a height printed for the article on one page (the page names them) are one printed size, two
    sizes of its shape: printed_width_height (beside the shape) or width_height_in_name (in the printed name)."""
    for width, height, joined in PAIRS:
        facts = [article['other'].get(width), article['other'].get(height)]
        if not all(facts) or any(f.get('bound') in ('minimum', 'maximum', 'approx') for f in facts):
            continue
        keys = [_size_key(f) for f in facts]
        pages = [{e.get('page') for e in f.get('evidence') or []} - {None} for f in facts]  # a known page
        if not all(isinstance(key, tuple) for key in keys) or not pages[0] & pages[1]:
            continue
        evidence = {json.dumps(e, sort_keys=True): e for f in facts for e in f.get('evidence') or []}
        article['other'][joined] = dict(value=pair_text(Pair(*keys, True)), unit=None, evidence=list(evidence.values()))
        del article['other'][width], article['other'][height]

def _one_pair(sizes):
    """At one source level, sizes that agree with two sizes of the shape (a Pair) are that Pair, the most precise
    one: named width and height first, then ranges (engineer: '12 x 8' and width 12, height 6-10 are one)."""
    pairs = [size for size in sizes if isinstance(size.key, Pair)]

    def precision(size):
        return size.key.ordered, sum(len(k) == 2 for k in (size.key.width, size.key.height))

    found = [max((p for p in pairs if _agree(size.key, p.key)), key=precision, default=None) for size in sizes]
    return [size if pair is None else size._replace(key=pair.key, text=pair.text) for size, pair in zip(sizes, found)]

def _printed_angle(article, rows=()):
    """The angle printed on the part that limits its use (the number with the degree sign): constraint_angle, as
    a number, [min, max] or the angles of one page 'a | b'; chosen like the constraint (_printed_limit). Angle
    properties: knowledge/field_names.json (constraint_angle)."""
    candidates = [(name, value) for name, value in article['other'].items() if name in ANGLE_PROPERTIES]
    _printed_limit(article, rows, ANGLE, candidates, ('constraint_angle', *ANGLE_PROPERTIES))

class Printed(NamedTuple):
    """A printed limit of an article (its size, its angle): its field, the property names of the value beside the
    drawn shape and in the printed name, and how its values are read."""

    field: str
    beside: tuple
    in_name: tuple
    values: object  # fact -> [(key, text)]
    key: object  # a conflict claim's text -> key, or None
    fact: object  # (key, bound=None, **extra) -> fact
    drawn: bool  # an assembly drawing alone gives it

SIZE = Printed(
    'constraint', tuple(BESIDE_SHAPE), tuple(IN_NAME), _page_sizes, lambda v: _size_key(dict(value=v)), _size_fact, True
)

ANGLE = Printed('constraint_angle', ANGLE_BESIDE, ANGLE_IN_NAME, angle_values, angle_or_printed, angle_fact, False)

def _printed_limit(article, rows, kind, candidates, fields):
    """kind.field from the candidates (name, fact), in source order (engineer).

    A table or a single profile (profile sheet) gives it; an assembly drawing gives a size (kind.drawn) only when
    neither prints one, an angle never (engineer 2026-12-13). In each source the value printed beside the drawn shape (kind.beside) comes before any other,
    such as one in the printed name. The table wins: a profile sheet's value equal to it, inside its range, or a
    range holding it agrees; another one is a question. A size in the printed name (kind.in_name) is taken only
    when no other size is printed, and never asked about (2026-12-16). Values that agree give the range when one of
    them is a range (engineer: 8 inside 7-9 gives 7-9), else the one value. Different values of one level on two
    pages give none, with a question, unless each page prints the same ones; values printed on one page are all
    kept, 'a | b'. The questions about them (fields) are kind.field's: answering it fills it."""
    level = page_levels(output for _, output in rows)

    def rank_of(evidence):  # a page this article's rows do not show: a table cell or a linked article's table
        tabled = evidence.get('kind') == 'table' or str(evidence.get('text') or '').startswith('linked article')
        return level.get(evidence.get('page'), TABLE if tabled else DRAWING)

    # Each size, at each source level printing it (rule 2.1), with the pages printing it there, whether it is
    # printed beside the drawn shape and whether it is read from a printed name.
    entries = []
    for name, fact in candidates:
        if not fact:
            continue
        evidence = fact.get('evidence') or [{}]
        ranks = {rank_of(e) for e in evidence}
        if ranks == {DRAWING} and not kind.drawn:  # an assembly drawing alone gives no angle: it stays in other
            continue
        # an assembly drawing gives the size only when no table or profile sheet prints one (engineer 2026-12-13)
        for rank in sorted(ranks - {DRAWING} or ranks):
            on = sorted({e.get('page') for e in evidence if rank_of(e) == rank}, key=lambda p: (p is None, p or 0))
            entries += [
                Size(key, rank, on, fact, name in kind.beside, name in kind.in_name or _in_name(fact), text)
                for key, text in kind.values(fact)
            ]

    # a size printed in the article's name gives the constraint only when no table or profile sheet prints another
    # size for it, and is never asked about beside one (engineer 2026-12-16); it still comes before a size only an
    # assembly drawing prints, as any size a table or profile sheet prints does (2.1)
    printed = [size for size in entries if (size.beside or not size.named) and size.rank != DRAWING]
    if kind is SIZE and printed:
        entries = [size for size in entries if size.beside or not size.named]
    if any(size.rank != DRAWING for size in entries):  # a drawing's size, beside a better one, raises no question
        entries = [size for size in entries if size.rank != DRAWING]
    entries = _one_size_each(entries)

    # In each source, page by page: the size beside the shape, else one not read from a name, else any.
    def tier(size):
        return 0 if size.beside else 1 if not size.named else 2

    # a size beside the shape that _merge set aside for its question (another source printed another one) is
    # still printed beside the shape on its pages
    beside_on = {
        (level.get(p, DRAWING), p)
        for c in article['conflicts']
        if c['field'] in kind.beside
        for claim in c['claims']
        for p in claim['pages']
    }

    def above(size, page):  # the sizes of a better tier printed on the page at the same source level
        return [o.key for o in entries if o.rank == size.rank and page in o.pages and tier(o) < tier(size)]

    kept = [
        size
        for size in entries
        if not size.pages
        or not all(above(size, page) or (tier(size) > 0 and (size.rank, page) in beside_on) for page in size.pages)
    ]
    # a size set aside for a better one on its page (the name's size for the one beside the shape) agrees with it,
    # or is a question (engineer)
    set_aside = [size for size in entries if not any(size is k for k in kept)]
    disputed = [s for s in set_aside if any(above(s, p) and not _within(s.key, above(s, p)) for p in s.pages)]
    agreeing = [s for s in set_aside if not any(s is d for d in disputed)]
    entries = kept

    # The questions on these sizes are the constraint's, decided here; sizes only assembly drawings print never
    # give it, so they are asked about by no one (engineer).
    def drawn_only(conflict):
        return all(level.get(p, DRAWING) == DRAWING for claim in conflict['claims'] for p in claim['pages'])

    article['conflicts'] = [
        dict(c, field=kind.field) if c['field'] in fields else c
        for c in article['conflicts']
        if c['field'] not in fields or not drawn_only(c)
    ]
    if not entries:
        return
    best = min(size.rank for size in entries)
    top = _one_pair([size for size in entries if size.rank == best])
    top_keys = list(dict.fromkeys(size.key for size in top))
    by_page = defaultdict(set)
    for size in top:
        for page in size.pages:
            by_page[page].add(size.key)
    same_everywhere = len({frozenset(keys) for keys in by_page.values()}) == 1

    def agrees(conflict):  # every size it names is the one taken, agrees with it, or is a drawing's
        def fine(claim):
            key = kind.key(claim['value'])
            pages = [p for p in claim['pages'] if p is not None]
            lowest = min((level.get(p, DRAWING) for p in pages), default=DRAWING)
            return key is not None and (_within(key, top_keys) or lowest == DRAWING)

        return conflict['field'] == kind.field and all(fine(claim) for claim in conflict['claims'])

    # A size conflict left on a higher source level (two tables disagree) leaves no size to take.
    blocked = any(
        level.get(int(page), DRAWING) < best
        for c in article['conflicts']
        if c['field'] == kind.field and not agrees(c)
        for claim in c['claims']
        for page in claim['pages']
        if page is not None
    )
    # sizes agreeing with the size taken, from any source but a drawing: a range among them is taken (engineer)
    ranges = [
        (size.rank, tier(size), size.key, size.fact.get('evidence') or [], size.text) for size in entries + agreeing
    ]
    ranges += [
        (lowest, 1, key, [dict(page=p) for p in pages], claim['value'])
        for c in article['conflicts']
        if agrees(c)
        for claim in c['claims']
        if (key := kind.key(claim['value']))
        and (pages := [p for p in claim['pages'] if p is not None])
        and (lowest := min(level.get(p, DRAWING) for p in pages)) != DRAWING
    ]
    article['conflicts'] = [c for c in article['conflicts'] if not agrees(c)]
    evidence = list(
        {json.dumps(e, sort_keys=True): e for size in top for e in size.fact.get('evidence') or []}.values()
    )
    texts = {}
    for size in top:
        texts.setdefault(size.key, size.text)
    if not blocked and len(top_keys) == 1:  # one size at the best level: it wins
        fact = top[0].fact
        article[kind.field] = kind.fact(top_keys[0], fact.get('bound') or 'exact', evidence=evidence)
        one = top_keys[0]
        if isinstance(fact.get('value'), str) and ' | ' in fact['value'] or isinstance(one, Pair):
            article[kind.field] = dict(value=texts[one], unit=None, evidence=evidence)  # as printed
        # the one size lies in a range printed for the article, or is one of two sizes of its shape (more precisely
        # printed elsewhere): those
        pairs = [r for r in ranges if _key_precision(r[2]) > _key_precision(one) and _agree(one, r[2])]
        pairs = sorted(sorted(pairs, key=lambda r: r[:2]), key=lambda r: _key_precision(r[2]), reverse=True)
        holders = pairs[:1] or sorted([r for r in ranges if _inside(one, r[2])], key=lambda r: r[:2])
        if holders and (pairs or len(one) == 1):
            more = [e for e in holders[0][3] if e not in evidence]
            article[kind.field] = kind.fact(holders[0][2], evidence=evidence + more)
            if pairs:
                article[kind.field] = dict(value=holders[0][4], unit=None, evidence=evidence + more)
    elif not blocked and same_everywhere:  # sizes printed on one page, or the same ones on each page (rule 7.2)
        article[kind.field] = dict(value=' | '.join(texts[key] for key in top_keys), unit=None, evidence=evidence)
    # A question: a lower source printing another size, or the best level printing different sizes on two pages.
    others = [size for size in entries if size.rank > best and not _within(size.key, top_keys)] + disputed
    if others or not same_everywhere:
        pages = defaultdict(set)
        shown = {}  # two sizes of a shape as printed
        for size in top + others:
            pages[size.key].update(p for p in size.pages if p is not None)
            shown.setdefault(size.key, size.text)
        claims = [
            (
                dict(
                    kind.fact(key, evidence=[dict(page=p) for p in sorted(found)]),
                    **(dict(value=shown[key]) if isinstance(key, Pair) else {}),
                ),
                None,
            )
            for key, found in pages.items()
        ]
        if conflict := find_conflict(kind.field, claims):
            article['conflicts'].append(conflict)
