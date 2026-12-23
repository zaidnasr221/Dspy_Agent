"""One record per article from its rows in every detail: each field's value in source order (rule 2.1), what the rows
print differently as a conflict, and the installation values by place."""

import json
import re
from collections import defaultdict
from copy import deepcopy

from cwc_catalogue.knowledge.fields import ARTICLE_FIELDS
from cwc_catalogue.knowledge.rules import PURPOSE
from cwc_catalogue.postprocess.angles import ANGLE_PROPERTIES
from cwc_catalogue.postprocess.articles import field_name
from cwc_catalogue.postprocess.conflicts import (
    claim_pages,
    claim_text,
    find_conflict,
    is_ditto,
    merge_conflicts,
    place_of,
    value_key,
)
from cwc_catalogue.postprocess.counts import _is_rule, _normalised, _split_rules
from cwc_catalogue.postprocess.lengths import LENGTH_FIELDS, Pair, comparison_key, is_repeat_span
from cwc_catalogue.postprocess.names import SIZES, _role_text, infill_name, other_name, printed_name
from cwc_catalogue.postprocess.scope import (
    added_up_names,
    canonical_material,
    is_blank,
    material_kinds,
    unnumbered_roles,
)
from cwc_catalogue.postprocess.sizes import _agree, _close, _pair_precision, _size_key, nonnumeric_depth
from cwc_catalogue.postprocess.source_order import DRAWING, TABLE, output_level, page_levels

FIELDS = ARTICLE_FIELDS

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

def _printed_role(record, rows):
    """printed_role: from the table, then the profile sheet; a drawing's label is never one. A name holding another
    is its full name (no question); another name is a conflict, and the first source's first name is kept."""
    named = [
        (output_level(output), _role_text(row), output['page'])
        for row, output in rows
        if output_level(output) < DRAWING
    ]
    # the table first (rule 2.1), and in it a name before a text that only says what the part is for
    named = sorted((n for n in named if n[1]), key=lambda n: (n[0], bool(PURPOSE.match(n[1]))))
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

    conflicts = row.get('conflicts') or []
    role = _role_text(row) if conflicts else None
    here = [c for c in conflicts if other_name(c['field'], role) == name and at_value(c)]
    readings = []  # in the order the detail printed them
    for claim in (claim for conflict in here for claim in conflict['claims']):
        if text(claim) == taken:
            if not any(r is fact for r, _ in readings):
                readings.append((fact, own))
            continue
        if any(text(dict(value=claim_text(r))) == text(claim) for r, _ in readings):
            continue
        printed = dict(fact, value=claim['value'], unit=None, bound=None)
        if 'per' in printed:  # a count's: no other value holds one
            printed['per'] = None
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
        drawn_infills=[],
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
        if all(infill_name(name, e[0]) for e in entries):  # those of drawings wait for the tables' (_confirm_infills)
            record['drawn_infills'] += [(name, fact, page) for fact, page, rank in entries if rank == DRAWING]
            entries = [e for e in entries if e[2] != DRAWING]
        if not entries:
            continue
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
