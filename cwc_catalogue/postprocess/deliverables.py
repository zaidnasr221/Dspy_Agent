"""Catalogue deliverables of the classification process.

ARTICLE DB : one record per article (profile_id) across the whole catalogue, with
             profile_id, profile_role, depth, edge_spacing, spacing, quantity, material, finish,
             color and all else found ('other'); every value keeps its evidence.
RELATION DB: every published relation (verified, or name with name on the static rules: clamped, bonded, fixed,
             supported, movement, insertion, sealed, composed, used_with, other + clarification) with fastener_assigned
             for 'fixed' only, and each detail with relations or angles, with the angles printed in it.

Built only from validated per-detail outputs, so nothing here is new extraction: it is the
merge of what each detail proved. Disagreeing values are never averaged or chosen silently:
every other value is listed in 'conflicts' with its page; the article's printed role keeps the first
source's name on a conflict, and the article table hides any other conflicted value.
"""

import json
import re
from collections import defaultdict
from typing import NamedTuple
from copy import deepcopy
from cwc_catalogue.postprocess.articles import field_name
from cwc_catalogue.postprocess.source_order import DRAWING, TABLE, output_level, page_levels
from cwc_catalogue.postprocess.conflicts import (
    claim_pages,
    claim_text,
    find_conflict,
    is_ditto,
    merge_conflicts,
    place_of,
    value_key,
)
from cwc_catalogue.postprocess.angles import ANGLE_PROPERTIES, angle_fact, angle_or_printed, angle_values
from cwc_catalogue.postprocess.angles import BESIDE_SHAPE as ANGLE_BESIDE, IN_NAME as ANGLE_IN_NAME
from cwc_catalogue.postprocess.lengths import LENGTH_FIELDS, Pair, comparison_key, is_repeat_span, length_key, pair_key
from cwc_catalogue.postprocess.lengths import pair_text
from pydantic import ValidationError

from cwc_catalogue.contracts.schema import CatalogueArticle, validate_deliverables
from cwc_catalogue.knowledge.rules import knowledge
from cwc_catalogue.knowledge.numbers import bound_prefix, parse_length
from cwc_catalogue.postprocess.scope import (
    added_up_names,
    canonical_material,
    component_names,
    count_range,
    material_kinds,
)
from cwc_catalogue.postprocess.scope import is_blank, non_curtain_wall, page_share, parse_count, unnumbered_roles
from cwc_catalogue.knowledge.fields import ARTICLE_FIELDS

FIELDS = ARTICLE_FIELDS

def _key(row, output):
    if row['profile_id']:
        return 'id:' + row['profile_id']
    # A part without a printed ID cannot be matched across details: it stays its own record.
    return f"local:{output['detail_id']}:{row['occurrence_id'] or row['label']}"

def _same(a, b, field):
    def comparable(fact):
        fields = {k: v for k, v in (fact or {}).items() if k != 'evidence' and v is not None}
        if re.fullmatch(r'\s*-?\d+(?:\.\d+)?\s*', str(fields.get('value', ''))):  # '265' is 265.0
            fields['value'] = float(fields['value'])
        elif isinstance(fields.get('value'), str):  # 'EPDM' is 'epdm': the deliverables are lowercase
            fields['value'] = ' '.join(fields['value'].casefold().split())
        if field in LENGTH_FIELDS and 'value' in fields:
            fields['value'] = comparison_key(
                field, fields['value'], fields.pop('unit', None), fields.pop('bound', None)
            )
        return fields

    return comparable(a) == comparable(b)

def _rank(row):
    return 0 if row['evidence_status'] == 'explicit' else 1

def nonnumeric_depth(fact):
    """A depth that is not a printed size: a symbol or a rule ('L - 92'). A printed number, range ('6-7'),
    diameter ('Ø8'), two sizes ('12 x 8') or sizes of one page ('6 mm | 8 mm') is the article's size
    (_printed_constraint)."""
    if not fact or fact.get('value') is None:
        return False
    return not _page_sizes(fact)

def _append_conflict(record, field, left, right, left_page, right_page):
    """Records the conflict of two values; True when they are printed on different pages (by their evidence: a
    value read in one detail may be printed on another page), the case a same source level leaves null."""
    if conflict := find_conflict(field, [(left, left_page), (right, right_page)]):
        record['conflicts'].append(conflict)
    return bool(conflict) and len({page for claim in conflict['claims'] for page in claim['pages']}) > 1

def _place(fact):
    """Where a value is printed: condition, rail, datum and rail end (conflicts.place_of); the other end of a rail
    is another place (rule 7.1)."""
    return tuple(place_of(fact))

def _role_text(row):
    """The name a table or profile sheet prints for the part: its description, else its printed role, else its
    label apart from the number ('Reducer 411406' is 'Reducer')."""
    description = ((row.get('other') or {}).get('description') or {}).get('value')
    role = row['profile_role'] if row['profile_role'] not in ('other', 'fixation_point') else None
    text = ' '.join(str(description or role or printed_name(row) or '').split())
    return text if re.search(r'[^\W\d_]{3}', text) else None

def _printed_role(record, rows):
    """printed_role: from the table, then the profile sheet; a drawing's label is never one. A name holding another
    is its full name (no question); another name is a conflict, and the first source's first name is kept."""
    named = [
        (output_level(output), _role_text(row), output['page'])
        for row, output in rows
        if output_level(output) < DRAWING
    ]
    named = sorted((n for n in named if n[1]), key=lambda n: n[0])  # the table first (rule 2.1)
    if not named:
        return None
    rank, chosen, page = named[0]
    names = [chosen]

    def bare(text):  # case and spaces apart
        return ''.join(text.casefold().split())

    def part_of(short, full):  # the same name, or a name of two words or more inside another ('Clamp block')
        return bare(short) == bare(full) or (len(short.split()) >= 2 and bare(short) in bare(full))

    for other_rank, text, other_page in named[1:]:
        if any(part_of(text, n) for n in names):
            continue
        longer = next((i for i, n in enumerate(names) if part_of(n, text)), None)
        if longer is not None:  # the full name of one taken ('14mm Clamp block for 2 sided structural'): it
            names[longer] = text
            continue
        if other_page == page and other_rank == rank:  # names of one source on one page are each printed (7.2)
            names.append(text)
            continue
        # another name: the first source's first one is kept (review 2026-12-16), the other is a question
        _append_conflict(record, 'printed_role', dict(value=chosen), dict(value=text), page, other_page)
    return ' | '.join(names)

PLACED = ('edge_spacing', 'spacing', 'quantity')  # installation values: one per place (rule 7.1)

def _places(entries):
    """Readings of an installation value grouped by place, the first reading's place first. A reading with no
    rail end holds for both ends (rule 5.2): it is also read, as a shadow, at each end printed on its rail."""
    groups = []
    for entry in entries:
        key = _place(entry[0])
        group = next((g for g in groups if g[0] == key), None)
        if group is None:
            groups.append((key, [entry], []))
        else:
            group[1].append(entry)
    for key, _, shadows in groups:
        if key[3] is not None:
            shadows += [e for other, items, _ in groups if other[3] is None and other[:3] == key[:3] for e in items]
    return [(items, shadows) for _, items, shadows in groups] or [([], [])]

# 'approx 2': a count as printed (knowledge/spacing_notation.json approximate_markers)
_MARKERS = '|'.join(map(re.escape, sorted(knowledge('spacing_notation')['approximate_markers'], key=len, reverse=True)))
APPROX = re.compile(rf'(?i)\s*(?:{_MARKERS})\s*\d+(?:\.\d+)?(?:\s+.*)?')

def _is_count_text(value):
    """A count as printed: a count, or an approximate one ('approx 2')."""
    return _count(value) is not None or (isinstance(value, str) and APPROX.fullmatch(value) is not None)

def joined_counts(value):
    """Counts of one page joined 'a | b' ('2 per side | 4 per transom'): kept as printed."""
    return isinstance(value, str) and ' | ' in value and all(map(_is_count_text, value.split(' | ')))

def _is_rule(value):
    """A printed quantity rule ('As per grids'): text that is no count."""
    return isinstance(value, str) and not _is_count_text(value) and not joined_counts(value)

def _split_rules(fact):
    """A joined text of counts and rules ('2 | as per grids'): (the counts, or None; the rules, or None)."""
    parts = str(fact['value']).split(' | ')
    counts, rules = [p for p in parts if _is_count_text(p)], [p for p in parts if not _is_count_text(p)]
    return (
        dict(fact, value=' | '.join(counts)) if counts else None,
        dict(fact, value=' | '.join(rules)) if rules else None,
    )

def _normalised(field, fact):
    """A count printed as text is a number or [min, max]; a length printed as text is in mm."""
    if field == 'quantity' and isinstance(fact.get('value'), str) and (count := _count(fact['value'])):
        return dict(fact, value=count[0], bound=count[1] or fact.get('bound'), per=count[2] or fact.get('per'))
    if field in LENGTH_FIELDS and isinstance(fact.get('value'), str):
        if (parsed := parse_length(fact['value'], fact.get('unit'))) is not None:
            return dict(fact, value=parsed[0], unit='mm', bound=parsed[1] or fact.get('bound'))
    return fact

def _printed(fact):
    """What a reading prints, apart from where (its place is compared before, by _places)."""
    return {k: fact.get(k) for k in ('value', 'unit', 'bound', 'per')}

def _one_value(a, b, field):
    """Two readings print one value: the same value in mm or as printed ('16 mm' and 16; 'EPDM' and 'epdm')."""
    same_text = ' '.join(claim_text(a).casefold().split()) == ' '.join(claim_text(b).casefold().split())
    if same_text or _same(_printed(a), _printed(b), field) or value_key(field, a) == value_key(field, b):
        return True
    # two sizes of a shape ('12 x 8') and the same sizes, either way round, or a range holding them (engineer)
    keys = (_size_key(a), _size_key(b)) if field in SIZES or field in LENGTH_FIELDS else (None, None)
    same_bound = (a.get('bound') or 'exact') == (b.get('bound') or 'exact')
    if None not in keys and same_bound and _close(*keys):  # one size printed with another precision (19.49, 19.5)
        return True
    return field in SIZES and None not in keys and any(isinstance(k, Pair) for k in keys) and _agree(*keys)

def _pair_precision(fact):
    """How precisely a size reads: two sizes named width and height, then two sizes, ranges first; else none."""
    return _key_precision(_size_key(fact))

def _key_precision(key):
    if not isinstance(key, Pair):
        return (0, False, 0)
    return (1, key.ordered, sum(len(k) == 2 for k in (key.width, key.height)))

def _resolve(field, entries, keep_all=False):
    """The value of one field at one place from its readings (fact, page, source level, shadow), in source order
    (rule 2.1): the highest source's value wins; values it prints on one page are all kept, 'a | b', and so are
    the same values printed on each page (7.2); different values of that level on two pages give none. A lower
    source printing another value, on any page, is a question; the higher value is kept. A shadow reading (a value
    printed with no rail end, read again at an end) is compared but never the value alone. keep_all: every value
    of the level is kept, 'a | b', with no question (sizes only assembly drawings print, engineer).
    Returns (value or None, conflict or None)."""
    if not entries:
        return None, None
    best = min(entry[2] for entry in entries)
    groups = []
    for fact, page, rank, shadow in entries:
        pages = claim_pages(fact, page)
        found = next((g for g in groups if _one_value(g['fact'], fact, field)), None)
        real = set() if shadow else {rank}  # the levels printing it at this place itself (not as a shadow)
        if found is None:
            groups.append(dict(fact=deepcopy(fact), page=page, pages={rank: set(pages)}, shadow=shadow, real=real))
            continue
        # the reading printed at this place, or the more precise size, is kept as the value
        if (found['shadow'] and not shadow) or (
            field in SIZES and _pair_precision(fact) > _pair_precision(found['fact'])
        ):
            found['fact'] = dict(deepcopy(fact), evidence=found['fact'].get('evidence') or [])
        evidence = found['fact'].setdefault('evidence', [])
        evidence.extend(e for e in fact.get('evidence') or [] if e not in evidence)
        found['pages'].setdefault(rank, set()).update(pages)
        found['shadow'] = found['shadow'] and shadow
        found['real'] |= real
    top = [g for g in groups if best in g['pages']]
    lower = [g for g in groups if best not in g['pages']]
    printed_on = {page for g in top for page in g['pages'][best]}
    same_everywhere = len({frozenset(i for i, g in enumerate(top) if p in g['pages'][best]) for p in printed_on}) <= 1
    printed_here = [g for g in top if best in g['real']]
    if not printed_here:
        value = None  # only the value printed with no rail end is printed here: it holds (or a question decides)
    elif len(top) == 1:
        value = top[0]['fact']
    elif same_everywhere or keep_all:
        evidence = [e for g in top for e in g['fact'].get('evidence') or []]
        # the values are printed at one place: the joined value keeps it (condition, rail, datum, rail end), as the
        # reading printed at this place gives it (a no-end value read here as a shadow has no rail end)
        keys = ('condition', 'rail', 'datum', 'edge_reference') if field == 'edge_spacing' else ('condition',)
        base, own = printed_here[0]['fact'], [g for g in top if not g['shadow']]
        where = {k: base.get(k) for k in keys if k in base}
        value = dict(
            {k: v for k, v in where.items() if v is not None and all(g['fact'].get(k) == v for g in own)},
            # a size kept under the name it was printed with says it ('3 mm (thickness) | 8 mm')
            value=' | '.join(
                claim_text(g['fact']).replace(' – ', '-')
                + (f" ({g['fact']['size_name']})" if len(top) > 1 and g['fact'].get('size_name') else '')
                for g in top
            ),
            unit=None,
            evidence=list({json.dumps(e, sort_keys=True): e for e in evidence}.values()),
        )
    else:
        value = None
    asked = top + lower if (lower or not same_everywhere) and not keep_all else []
    conflict = find_conflict(field, [(g['fact'], g['page']) for g in asked]) if len(asked) > 1 else None
    return value, conflict

def _row_readings(row, name, fact, level, levels):
    """The readings of one field in one row, each with its source level, and the row's conflicts read as them.
    The row's value is read at its own level - a table's, when its evidence is a table cell or a linked article.
    A conflict of the detail holding that value is at the value's place (assembly._pick asks per place): each of
    its values is read there (rows of one table), at the lower of the row's level and its pages' (levels: page
    -> source level), so a drawing's value on a table's page stays a drawing's. A conflict at another place
    stays a question."""
    tabled = any(
        e.get('kind') == 'table' or str(e.get('text') or '').startswith('linked article')
        for e in fact.get('evidence') or []
    )
    own = TABLE if tabled else level
    taken = ' '.join(claim_text(fact).casefold().split())

    def text(claim):
        return ' '.join(str(claim['value']).casefold().split())

    def at_value(conflict):  # an installation conflict names its place; another holds the value it is about
        if conflict.get('place') is not None:
            return conflict['place'] == place_of(fact)
        return any(text(c) == taken for c in conflict['claims'])

    here = [c for c in row.get('conflicts') or [] if other_name(c['field'], _role_text(row)) == name and at_value(c)]
    readings = []  # in the order the detail printed them
    for claim in (claim for conflict in here for claim in conflict['claims']):
        if text(claim) == taken:
            if not any(r is fact for r, _ in readings):
                readings.append((fact, own))
            continue
        if any(text(dict(value=claim_text(r))) == text(claim) for r, _ in readings):
            continue
        printed = dict(fact, value=claim['value'], unit=None, bound=None, per=None)
        printed['evidence'] = [dict(page=p, kind='detail') for p in claim['pages']]
        pages = [p for p in claim['pages'] if p is not None]
        readings.append((printed, max(level, min((levels.get(p, level) for p in pages), default=level))))
    if not any(r is fact for r, _ in readings):
        readings.insert(0, (fact, own))
    return readings, here

def _merge(rows):
    rows = sorted(rows, key=lambda pair: (output_level(pair[1]), _rank(pair[0])))  # source order first (engineer)
    first, _ = rows[0]
    # A numbered article is never the infill itself; 'other' never outranks a read family.
    banned = ('other', *(unnumbered_roles() if first['profile_id'] else ()))
    record = dict(
        profile_id=first['profile_id'],
        profile_role=next(
            (r['profile_role'] for r, _ in rows if r['profile_role'] not in banned), first['profile_role']
        ),
        role_clarification=first.get('role_clarification'),
        label=next((r['label'] for r, _ in rows if printed_name(r)), first['label']),  # a row that prints a name
        other={},
        places={},
        systems=[],
        occurrences=[],
        sources=[],
        conflicts=[],
        missing_information=[],
        evidence_status=first['evidence_status'],
        quantity_rules=[],
    )
    observed, readings, extras_of = [], defaultdict(list), defaultdict(list)
    levels = page_levels(output for _, output in rows)

    def take(field, fact, page, rank):  # one reading of an article field, as printed
        if (
            fact.get('value') is None  # nothing printed (an edge left unresolved): no reading
            or is_ditto(fact.get('value'))
            or is_blank(fact.get('value'))  # a cell printing nothing: no reading
            or (field == 'depth' and nonnumeric_depth(fact))
            or (field == 'spacing' and is_repeat_span(fact.get('value')))
        ):
            return
        fact = _normalised(field, fact)
        if field == 'quantity' and _is_rule(fact.get('value')):  # a rule is no count: other.quantity_rule
            counts, rule = _split_rules(fact)
            record['quantity_rules'].append(rule)
            if counts is None:
                return
            fact = _normalised(field, counts)
        observed.append((field, fact, page))
        readings[field].append((fact, page, rank))

    for row, output in rows:
        level, resolved = output_level(output), []  # resolved: the detail's conflicts read as values
        for field in FIELDS:
            # the row's value, and the same field printed at its other places in this detail
            for value in [row.get(field), *(row.get('places') or {}).get(field, [])]:
                if not value:
                    continue
                found, read = _row_readings(row, field, value, level, levels)
                resolved += read
                for fact, rank in found:
                    take(field, fact, output['page'], rank)
        extras = list(row.get('other', {}).items())
        if nonnumeric_depth(row.get('depth')):
            extras.append(('length', row['depth']))
        for printed, value in extras:
            name = other_name(printed, _role_text(row))
            if name == 'weight' and _per_length(value):  # '284 g/m': a weight per length (review 2026-12-16)
                name = 'mass_per_length'
            if name in SIZES and field_name(printed) not in SIZES and isinstance(value, dict):
                # a size kept under the name it was printed with ('thickness'): shown beside it when the article has
                # several sizes ('3 mm (thickness) | 8 mm')
                value = dict(value, size_name=field_name(printed).replace('_', ' '))
            found, read = _row_readings(row, name, value, level, levels)
            resolved += read
            for fact, rank in found:
                # a value read under the name of an article field ('material', a 'Quantity' column) is that field's
                if name in FIELDS:
                    take(name, fact, output['page'], rank)
                elif not is_ditto(fact.get('value')) and not is_blank(fact.get('value')):
                    observed.append((name, fact, output['page']))
                    extras_of[name].append((fact, output['page'], rank))
        # the detail's own conflicts read as its values above are decided there; any other stays a question
        left = [c for c in row.get('conflicts') or [] if not any(c is r for r in resolved)]
        record['conflicts'] += [dict(c, field=other_name(c['field'], _role_text(row))) for c in left]
        record['systems'] = sorted(set(record['systems']) | set(row.get('system') or []))
        record['occurrences'].append(
            dict(
                page=output['page'],
                detail_id=output['detail_id'],
                occurrence_id=row.get('occurrence_id'),
                label=row['label'],
                view_type=output.get('view_type'),
                profile_sheet=bool(output.get('profile_sheet')),
                detail_title=output.get('title'),
            )
        )
        record['sources'] += [s for s in row['sources'] if s not in record['sources']]
        record['missing_information'] += [
            m for m in row['missing_information'] if m not in FIELDS and m not in record['missing_information']
        ]
    # Each field in source order (rule 2.1), at each place it is printed (7.1): the article's own value is the one
    # at the place of its first reading; a value at another rail, end or condition is kept there.
    readings['material'] = _specific_materials(readings['material'])
    for field in FIELDS:
        groups = _places(readings[field]) if field in PLACED else [(readings[field], [])]
        results, disputed = [], defaultdict(set)
        for entries, shadows in groups:
            drawn = field == 'depth' and all(e[2] == DRAWING for e in entries)  # sizes of drawings only: kept
            value, conflict = _resolve(
                field, [(*e, False) for e in entries] + [(*e, True) for e in shadows], keep_all=drawn
            )
            if conflict:  # an installation value is asked about at its place (rail, end, condition)
                place = list(_place(entries[0][0])) if field in PLACED and entries else None
                record['conflicts'].append(dict(conflict, **(dict(place=place) if place and any(place) else {})))
            # a value for both ends differs at one end, printed there by the same or a higher source (2.1)
            if any(not _one_value(s[0], e[0], field) and e[2] <= s[2] for s in shadows for e in entries):
                disputed[_place(shadows[0][0])[:3]].add(_place(entries[0][0])[3])
            results.append((value, entries))
        for i, (value, entries) in enumerate(results):
            place = _place(entries[0][0]) if entries else None
            ends = disputed.get(place[:3], set()) if place and place[3] is None and value else set()
            if len(ends) == 2:
                value = None  # printed for both ends, another value at each end: none, with the questions
            elif ends:  # another value at one end: this value holds for the other end only
                other = 'x1' if 'x0' in ends else 'x0'
                reference = value.get('edge_reference') or dict(measured_from='rail_end')
                value = dict(value, edge_reference=dict(reference, rail_end=other))
            if i == 0:
                record[field] = value
            elif value is not None:
                record['places'].setdefault(field, []).append(value)
        if not readings[field]:
            record['missing_information'].append(field)
    for name, entries in extras_of.items():
        # sizes and angles of drawings only: kept, 'a | b'
        drawn = (name in SIZES or name in ANGLE_PROPERTIES) and all(e[2] == DRAWING for e in entries)
        if name in added_up_names() or all(infill_name(name, e[0]) for e in entries):
            # its notes, or the infills it is used with: every row and page adds one, never a conflict (ADR 5.4.11)
            best = min(e[2] for e in entries)
            entries, drawn = [(fact, page, best) for fact, page, _ in entries], True
        value, conflict = _resolve(name, [(*e, False) for e in entries], keep_all=drawn)
        if conflict:
            record['conflicts'].append(conflict)
        if value is not None:
            value.pop('size_name', None)  # shown in the joined sizes only; not a field of a value
            record['other'][name] = value
    record['printed_role'] = _printed_role(record, rows)
    if any(r['evidence_status'] == 'explicit' for r, _ in rows):
        record['evidence_status'] = 'explicit'
    record['conflicts'] = merge_conflicts(record['conflicts'], observed)
    return record

def _per_length(fact):
    """A weight printed per length ('284 g/m', unit 'kg/m'), not per piece ('12 g/pc')."""
    fact = fact if isinstance(fact, dict) else {}
    return (
        re.search(r'(?<![^\W\d_])k?g\s*/\s*m(?:tr|etre|eter)?\b', f"{fact.get('value')} {fact.get('unit') or ''}", re.I)
        is not None
    )

def _specific_materials(readings):
    """A general material word ('rubber') read beside a material it covers ('EPDM') is that material: its readings
    are left out, so the specific one is the value and no question is raised (field_names.json material_kinds)."""
    names = {canonical_material(str(fact.get('value'))) for fact, _, _ in readings}
    covered = {kind for kind, specific in material_kinds().items() if names & specific}
    return [r for r in readings if canonical_material(str(r[0].get('value'))) not in covered]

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

# read once: every size name below comes from knowledge/field_names.json (constraint, infill_constraint, depth)
_SIZES = {
    **knowledge('field_names')['constraint'],
    **knowledge('field_names')['infill_constraint'],
    **knowledge('field_names')['depth'],
}
SIZE_PROPERTIES = _SIZES['size_properties']
BESIDE_SHAPE = _SIZES['beside_shape']  # the size printed beside the drawn shape (reading.md)
IN_NAME = _SIZES['in_name']  # the size printed inside the printed name (reading.md)
SIZES = (*SIZE_PROPERTIES, *(n for n in BESIDE_SHAPE if n not in SIZE_PROPERTIES))
SIZE_WORDS = _SIZES['size_words']
WHOLE_PART_WORDS = {word for word, _ in SIZE_WORDS} | set(_SIZES['whole_part_words'])
PART_WORDS = set(_SIZES['part_words'])
INFILL_NAMES = tuple(_SIZES['infill_names'])

def other_name(text, role=None):
    """The name of a value read for an article (field_name), a size read under another name by its words
    (knowledge/field_names.json size_words): 'nominal_gasket_size' is nominal_size, 'section_height'
    printed_height, so it gives the constraint (engineer). A word naming a kind of part (part_words: 'gasket',
    'screw') is the article itself only when its printed name (role) holds it: a gasket's thickness printed on an
    adaptor's row is the gasket's, and keeps its name."""
    name = field_name(text)
    words = name.split('_')
    own = WHOLE_PART_WORDS | {w for w in PART_WORDS if w in (role or '').casefold()}
    if name in SIZES or name in IN_NAME or set(words) - own:  # a size of a piece, a part or a gap
        return name
    return next((size for word, size in SIZE_WORDS if word in words), name)

# the name a size was printed with, shown after it ('3 mm (thickness)'): words of size names only, never a condition
SIZE_NAME = re.compile(r'\s*\((?:%s)(?: (?:%s))*\)$' % (('|'.join(sorted(WHOLE_PART_WORDS | PART_WORDS)),) * 2), re.I)

def infill_name(name, fact=None):
    """A name for the infill (the glass or panel) the article is used with (field_names.json infill_names: the name
    starts with one), holding a number: 'infill_mm: 6'; 'infill_type: glass' names no thickness and stays in other."""
    if not str(name).casefold().startswith(INFILL_NAMES):
        return False
    return fact is None or any(ch.isdigit() for ch in str((fact or {}).get('value')))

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

def _out_of_scope_outputs(outputs):
    """Details that show doors, windows, vents or their hardware (not curtain wall)."""
    by_page = defaultdict(list)
    for output in outputs:
        by_page[output['page']].append(output)
    found = set()
    for items in by_page.values():
        hits = [o for o in items if non_curtain_wall(o.get('title'))]
        found.update(id(o) for o in (items if len(hits) >= page_share() * len(items) and hits else hits))
    return found

def out_of_scope_ids(outputs):
    """Detail IDs and occurrence IDs of door/window/vent details: their facts stay out of the table."""
    outside = _out_of_scope_outputs(outputs)
    ids = set()
    for output in outputs:
        if id(output) in outside:
            ids.add(output['detail_id'])
            ids.update(row['occurrence_id'] for row in output['article_database'] if row.get('occurrence_id'))
    return ids

def _detail_ref(output):
    return dict(page=output['page'], kind='detail', bbox=None, text=output.get('title'))

def _out_of_scope_row(row, output):
    row = deepcopy(row)
    evidence = [_detail_ref(output)]
    row['other'] = dict(row.get('other') or {})
    if row['profile_role'] != 'other':
        row['other']['model_role'] = dict(value=row['profile_role'], evidence=evidence)
    row['other']['scope'] = dict(value='non_curtain_wall', evidence=evidence)
    row['profile_role'] = 'other'
    return row

def _compact_ids(outputs):
    """'VE 116' is the article 'VE116' when the joined form is printed elsewhere in the document; a space between
    two digits ('100 200-4.5') is never part of an article number (review 2026-12-16): '100200-4.5'."""
    ids = {row['profile_id'] for output in outputs for row in output['article_database'] if row['profile_id']}
    joined = {re.sub(r'\s+', '', i): i for i in ids if not re.search(r'\s', i)}
    aliases = {}
    for i in (i for i in ids if re.search(r'\s', i)):
        if (whole := re.sub(r'\s+', '', i)) in joined:
            aliases[i] = joined[whole]
        elif (digits := re.sub(r'(?<=\d)\s+(?=\d)', '', i)) != i:
            aliases[i] = digits
    return aliases

INFILL_WORDS = re.compile(
    r'(?<![^\W\d_])(?:%s)(?![^\W\d_])' % '|'.join(n.replace('_', r'[\s_]+') for n in INFILL_NAMES), re.I
)

def _infills_used_with(articles, assemblies):
    """Parts used together for an infill ('used_with', condition '4 mm infill', 'infill 9 (44.2)'): that infill is
    an infill_constraint of each numbered part (ADR 5.4.11), kept in other.infill_used_with, every infill once
    (review 2026-12-16)."""
    by_id = {a['profile_id']: a for a in articles if a.get('profile_id')}
    for item in assemblies:
        if item['relation'] != 'used_with':
            continue
        for condition in item.get('conditions') or []:
            if not isinstance(condition, str) or not INFILL_WORDS.search(condition) or not re.search(r'\d', condition):
                continue
            infill = ' '.join(INFILL_WORDS.sub(' ', condition).split()).strip(' :,;-')
            for participant in item['participants']:
                article = by_id.get(participant['article'])
                if article is None or not infill:
                    continue
                fact = article['other'].get('infill_used_with')
                if not isinstance(fact, dict):  # a value read under that name is kept as the first infill
                    fact = dict(value='' if fact is None else fact, unit=None, evidence=[])
                    article['other']['infill_used_with'] = fact
                previous = '' if fact.get('value') is None else str(fact['value'])
                values = [v for v in previous.split(' | ') if v]
                if infill not in values:
                    fact['value'] = ' | '.join([*values, infill])
                source = dict(page=item['page'], kind='table', bbox=None, text=condition)
                evidence = fact.setdefault('evidence', [])
                if source not in evidence:
                    evidence.append(source)

def _composed(outputs, aliases, numbered):
    """{id(output): 'composed' relations}: a composite article read with the articles it is made of
    (scope_rules.json component_names: 'K10' read with 'profile: A1 | A2'), two or more, each printed as an article
    of the catalogue (review 2026-12-16). One relation per composite article, in the first detail that reads it."""
    found = {}  # composite article -> (its first output, its row there, its parts, evidence)
    for output in outputs:
        for row in output['article_database']:
            whole = aliases.get(row['profile_id'], row['profile_id'])
            if whole not in numbered:
                continue
            for name, fact in (row.get('other') or {}).items():
                if field_name(name) not in component_names() or not isinstance((fact or {}).get('value'), str):
                    continue
                parts = [p.strip() for p in re.split(r'\s*(?:[|,;+&/]|\band\b)\s*', fact['value']) if p.strip()]
                parts = [aliases.get(p, p) for p in parts]
                if not parts or any(p not in numbered or p == whole for p in parts):
                    continue
                first = found.setdefault(whole, (output, row, [], []))
                first[2].extend(p for p in parts if p not in first[2])
                evidence = fact.get('evidence') or [dict(page=output['page'], kind='table', bbox=None, text=None)]
                first[3].extend(e for e in evidence if e not in first[3])
    relations = defaultdict(list)
    for whole, (output, row, parts, evidence) in found.items():
        if len(parts) < 2:  # made of two articles or more: one partner printed beside it is what it is used with
            continue
        relations[id(output)].append(
            dict(
                assembly_id=f"composed:{output['detail_id']}:{whole}",
                detail_id=output['detail_id'],
                page=output['page'],
                view_type=output.get('view_type'),
                relation='composed',
                participants=[
                    dict(article=whole, role='composite', occurrence_id=row.get('occurrence_id'), name=None),
                    *(dict(article=p, role='component', occurrence_id=None, name=None) for p in parts),
                ],
                evidence=evidence,
                evidence_status='explicit',
            )
        )
    return relations

def _count(value):
    """A printed count as (value, bound, per): '2 per transom', 'min 2', a range '2-4 per side' or [2, 4] ([2, 4],
    'interval'); None when it is not a count (a rule)."""
    if isinstance(value, list) and len(value) == 2 and all(type(v) in (int, float) for v in value):
        return value, 'interval', None
    if count := parse_count(value):
        return float(count[0]), count[1], count[2]
    if found := count_range(value):
        return found[0], 'interval', found[1]
    return None

def _quantity_text(article):
    """A count printed as text ('2 per transom', '2-4') is the quantity, and counts of one page joined
    '2 per side | 4 per transom' stay as printed; a rule ('As per grids') is a rule, kept in other.quantity_rule
    wherever it is printed (a reading set aside by _merge, another place, other.quantity): the quantity stays
    null (no rule is applied) and is not asked for, the rule being what is printed."""
    rules = article.pop('quantity_rules', [])
    core = article.get('quantity')
    if core and _is_rule(core.get('value')):
        counts, rule = _split_rules(core)
        rules.append(rule)
        article['quantity'] = counts and _normalised('quantity', counts)
    elif core:
        article['quantity'] = _normalised('quantity', core)
    places = (article.get('places') or {}).get('quantity') or []
    if any(_is_rule(fact.get('value')) for fact in places):
        rules += [fact for fact in places if _is_rule(fact.get('value'))]
        article['places']['quantity'] = [fact for fact in places if not _is_rule(fact.get('value'))]
    extra = article['other'].pop('quantity', None)
    count = extra and _count(extra.get('value'))
    if count and article.get('quantity') is None:
        article['quantity'] = dict(
            extra,
            value=count[0],
            bound=count[1] or extra.get('bound'),
            per=count[2] or extra.get('per'),
            per_article=None,
            per_occurrence_id=None,
        )
    elif extra and not count and not joined_counts(extra.get('value')):
        rules.append(extra)
    if rules:
        once = {}
        for rule in rules:  # each rule once, whatever its letter case
            once.setdefault(' '.join(str(rule['value']).casefold().split()), rule)
        texts = list(once.values())
        kept = {k: v for k, v in texts[0].items() if k not in ('per', 'per_article', 'per_occurrence_id')}
        article['other'].setdefault(
            'quantity_rule',
            dict(
                kept,
                value=' | '.join(str(r['value']) for r in texts),
                evidence=[e for r in texts for e in r.get('evidence') or []],
            ),
        )
    if article.get('quantity') is not None or article['other'].get('quantity_rule'):
        article['missing_information'] = [m for m in article['missing_information'] if m != 'quantity']

def _length_rule(article):
    """Cutting formulas and printed length rules become one verbatim, unevaluated length_rule."""
    other = article['other']
    candidates = []
    for name in ('cutting_formula', 'length'):
        fact = other.get(name)
        if not fact or not isinstance(fact.get('value'), str) or parse_length(fact['value'], fact.get('unit')):
            continue
        first, _, rest = fact['value'].partition('\n')
        candidates.append(
            (name, dict(fact, value=first.strip(), condition=fact.get('condition') or rest.strip() or None))
        )
    if not candidates:
        return
    rule, moved = deepcopy(candidates[0][1]), set()
    for name, fact in candidates:
        if fact['value'] == rule['value']:
            rule['evidence'] += [e for e in fact.get('evidence', []) if e not in rule['evidence']]
            del other[name]
            moved.add(name)  # its questions are the length_rule's; a name left in other keeps its own
    other['length_rule'] = rule
    article['conflicts'] = [dict(c, field='length_rule') if c['field'] in moved else c for c in article['conflicts']]

def printed_name(article):
    """The name the catalogue prints for a part: its label without its article ID, sizes or notes
    ('Insert (A100), L=120mm' -> 'Insert'). None when the label is only its ID, or when the name
    was given by the reader to a drawn part that prints none ('role not printed')."""
    if (article.get('role_clarification') or '').startswith('role not printed'):
        return None
    head = re.split(r'[(,;]', article.get('label') or '', maxsplit=1)[0]
    if article.get('profile_id'):
        head = re.sub(r'(?<![\w.-])' + re.escape(article['profile_id']) + r'(?![\w.-])', ' ', head)
    head = ' '.join(head.split()).strip(' -:*†‡')
    return head if re.search(r'[^\W\d_]{3}', head) else None  # a size alone ('9 mm') is not a name

def build(catalogue, outputs, issues=None):
    """(article_db, relation_db) for one catalogue, validated against the deliverable contract. An article that
    breaks the contract is left out with its relations, never the whole catalogue: why, in issues (a list)."""
    outside = _out_of_scope_outputs(outputs)
    aliases = _compact_ids(outputs)
    grouped, order, in_scope = {}, [], defaultdict(bool)
    for output in outputs:
        for row in output['article_database']:
            if row['profile_id'] in aliases:
                row = dict(row, profile_id=aliases[row['profile_id']])
            if id(output) in outside:
                row = _out_of_scope_row(row, output)
            key = _key(row, output)
            in_scope[key] |= id(output) not in outside
            if key not in grouped:
                grouped[key] = []
                order.append(key)
            grouped[key].append((row, output))
    articles = [_merge(grouped[key]) for key in order]
    for article, key in zip(articles, order):
        if in_scope[key]:
            # Seen in a curtain-wall detail: keep its curtain-wall role, drop the out-of-scope notes.
            for name in ('scope', 'model_role'):
                article['other'].pop(name, None)
            article['conflicts'] = [c for c in article['conflicts'] if c['field'] not in ('scope', 'model_role')]
        else:
            article['conflicts'] = [c for c in article['conflicts'] if c['field'] != 'model_role']
        _quantity_text(article)
        _length_rule(article)
        _printed_constraint(article, grouped[key])
        _printed_angle(article, grouped[key])
        _offset_depth(article, grouped[key])
        _size_conflicts_once(article)
        _sizes_taken(article)
        # the description is the printed role's source: its question is the printed role's (review 2026-12-16)
        article['conflicts'] = [c for c in article['conflicts'] if c['field'] != 'description']
        for field in FIELDS:
            extra, core = article['other'].get(field), article.get(field)
            if extra and core and extra['value'] == core['value']:
                del article['other'][field]
    dropped = set()
    for article in list(articles):
        try:
            CatalogueArticle.model_validate(article)
        except ValidationError as error:
            articles.remove(article)
            dropped |= {article.get('profile_id'), article.get('label')} - {None}
            if issues is not None:
                why = ' '.join(str(error).split())
                issues.append(f"{article.get('profile_id') or article.get('label')}: left out, {why}")
    labels = {a['label'] for a in articles}
    numbered = {a['profile_id'] for a in articles if a.get('profile_id')}
    composed = _composed(outputs, aliases, numbered)
    groups = [
        (r['participants'][0]['article'], {p['article'] for p in r['participants']})
        for items in composed.values()
        for r in items
    ]
    assemblies = []
    for output in outputs:
        for item in [*output['assembly_database'], *composed.get(id(output), [])]:
            item = deepcopy(item)
            for participant in item['participants']:
                participant['article'] = aliases.get(participant['article'], participant['article'])
            parts = {p['article'] for p in item['participants']}
            if item['relation'] == 'used_with' and any(whole in parts and parts <= group for whole, group in groups):
                continue  # the parts of a composite article are its 'composed' relation, not used with it too
            fastener = item.get('fastener_assigned')
            if fastener and fastener.get('article_id') in aliases:
                fastener['article_id'] = aliases[fastener['article_id']]
            if dropped & {p['article'] for p in item['participants']}:
                continue  # a relation of an article left out
            assemblies.append(dict(item, catalogue=catalogue, detail_title=output.get('title')))
    # Each detail with relations or angles: where it is, its system and the angles printed in it.
    details = []
    for output in outputs:
        angles = deepcopy(output.get('angles') or [])
        for angle in angles:
            for part in angle.get('between') or []:
                part['article'] = aliases.get(part['article'], part['article'])
            if dropped & {p['article'] for p in angle.get('between') or []}:
                angle['between'] = None  # a part left out: the angle is kept for the detail
        if output['assembly_database'] or composed.get(id(output)) or angles:
            details.append(
                dict(
                    detail_id=output['detail_id'],
                    page=output['page'],
                    detail_title=output.get('title'),
                    view_type=output.get('view_type'),
                    position=output.get('position'),
                    system=(output.get('system') or {}).get('type'),
                    angles=angles,
                )
            )
    _infills_used_with(articles, assemblies)
    # A participant without a printed ID is named by its label; keep it resolvable in the Article DB.
    missing = (
        {p['article'] for a in assemblies for p in a['participants']}
        | {p['article'] for d in details for a in d['angles'] for p in a.get('between') or []}
    ) - (labels | {a['profile_id'] for a in articles})
    if missing:
        raise ValueError(f'Assembly participants missing from the Article DB: {sorted(missing)}')
    return validate_deliverables(
        dict(catalogue=catalogue, articles=articles), dict(catalogue=catalogue, assemblies=assemblies, details=details)
    )
