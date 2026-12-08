"""Catalogue deliverables of the classification process.

ARTICLE DB : one record per article (profile_id) across the whole catalogue, with
             profile_id, profile_role, depth, edge_spacing, spacing, quantity, material, finish,
             color and all else found ('other'); every value keeps its evidence.
ASSEMBLY DB: every verified relation (clamped, bonded, fixed, supported, movement, insertion,
             other + clarification) with fastener_assigned for 'fixed' only.

Built only from validated per-detail outputs, so nothing here is new extraction: it is the
merge of what each detail proved. Disagreeing values are never averaged or chosen silently:
every other value is listed in 'conflicts' with its page; the article's role is left unresolved
on a conflict, and the article table hides any other conflicted value.
"""

import json
import re
from collections import defaultdict
from copy import deepcopy
from facade_dspy.catalogue.articles import field_name
from facade_dspy.catalogue.source_order import DRAWING, output_level, page_levels
from facade_dspy.catalogue.conflicts import claim_pages, find_conflict, is_ditto, merge_conflicts
from facade_dspy.catalogue.lengths import LENGTH_FIELDS, comparison_key, is_repeat_span, length_key
from facade_dspy.contracts.schema import validate_deliverables
from facade_dspy.knowledge.rules import knowledge, label_words
from facade_dspy.knowledge.numbers import parse_length
from facade_dspy.catalogue.scope import count_range, non_curtain_wall, page_share, parse_count, unnumbered_roles
from facade_dspy.knowledge.fields import ARTICLE_FIELDS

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
    """A depth that is not a printed number: a symbol or a rule. A printed number or range is the article's
    constraint (_printed_constraint)."""
    if not fact or fact.get('value') is None:
        return False
    value = fact['value']
    if isinstance(value, list) and len(value) == 2:
        return any(parse_length(v, fact.get('unit')) is None for v in value)
    return type(value) not in (int, float) and parse_length(value, fact.get('unit')) is None

def _append_conflict(record, field, left, right, left_page, right_page):
    """Records the conflict of two values; True when they are printed on different pages (by their evidence: a
    value read in one detail may be printed on another page), the case a same source level leaves null."""
    if conflict := find_conflict(field, [(left, left_page), (right, right_page)]):
        record['conflicts'].append(conflict)
    return bool(conflict) and len({page for claim in conflict['claims'] for page in claim['pages']}) > 1

def _place(fact):
    """Where a value is printed: condition, rail, rail end and datum; the other end of a rail is another place
    (rule 7.1), as in assembly._installation_place."""
    end = (fact.get('edge_reference') or {}).get('rail_end')
    return (*(label_words(fact.get(k)) for k in ('condition', 'rail', 'datum')), end)

def _same_place(a, b):
    """Two values printed at one place: the same condition, rail and datum, and the same rail end - a value
    printed with no end holds for both ends (rule 5.2), so it is at the place of either."""
    left, right = _place(a), _place(b)
    return left[:3] == right[:3] and (left[3] == right[3] or None in (left[3], right[3]))

def _at_place(record, field, value, page, rank, kept):
    """A value printed at another place than the article's own (another rail, end or condition) is kept there,
    compared with the values already kept at the same place by the same rules: the same value adds its evidence;
    on one page both are kept (7.2); on two pages the higher source wins with a question, the same level keeps
    none (2.1). Returns the conflict to ask about, or None."""
    for entry in kept.setdefault(field, []):
        if not _same_place(entry['fact'], value):
            continue
        if _same(entry['fact'], value, field):
            evidence = entry['fact'].setdefault('evidence', [])
            evidence.extend(e for e in value.get('evidence', []) if e not in evidence)
            return None
        conflict = find_conflict(field, [(entry['fact'], entry['page']), (value, page)])
        if conflict and len({p for claim in conflict['claims'] for p in claim['pages']}) > 1:
            entry['tied'] = entry['tied'] or rank == entry['rank']
            return conflict
    fact = deepcopy(value)
    kept[field].append(dict(fact=fact, page=page, rank=rank, tied=False))
    record['places'].setdefault(field, []).append(fact)
    return None

def _role_text(row):
    """The name a table or profile sheet prints for the part: its description, else its printed role, else its
    label apart from the number ('Reducer 411406' is 'Reducer')."""
    description = ((row.get('other') or {}).get('description') or {}).get('value')
    role = row['profile_role'] if row['profile_role'] not in ('other', 'fixation_point') else None
    text = ' '.join(str(description or role or printed_name(row) or '').split())
    return text if re.search(r'[^\W\d_]{3}', text) else None

def _printed_role(record, rows):
    """printed_role: from the table, then the profile sheet; a drawing's label is never one. A different name
    from a lower source is a conflict; from the same source, the name is null with the conflict."""
    named = [
        (output_level(output), _role_text(row), output['page'])
        for row, output in rows
        if output_level(output) < DRAWING
    ]
    named = [n for n in named if n[1]]
    if not named:
        return None
    rank, chosen, page = named[0]
    names, tied = [chosen], False
    for other_rank, text, other_page in named[1:]:
        if any(''.join(text.casefold().split()) == ''.join(n.casefold().split()) for n in names):  # case, spaces
            continue
        if other_page == page:  # names on one page are each printed, not a conflict (engineer: two pages)
            names.append(text)
            continue
        printed = _append_conflict(record, 'printed_role', dict(value=chosen), dict(value=text), page, other_page)
        tied = tied or printed and other_rank == rank
    return None if tied else ' | '.join(names)

def _one_page(conflicts, chosen_pages=None, tied=()):
    """(conflicts between pages, {field: [values]} of conflicts whose values are all printed on one page).
    chosen_pages: {field: the pages its value was taken from}; values of one page are joined only on them -
    on another page they differ from the value taken, so they stay a conflict (rule 2.1). tied: fields whose values
    are not joined - none taken (the same level on two pages), or a lower source differing on the page of the
    value taken (that value kept): their values of one page stay in the question too."""
    kept, one_page = [], {}
    for conflict in conflicts:
        claims = conflict['claims']
        pages = {tuple(c['pages']) for c in claims}
        on = claims[0]['pages'][0] if claims[0]['pages'] else None
        chosen = (chosen_pages or {}).get(conflict['field']) or {on}
        if len(pages) == 1 and len(claims[0]['pages']) == 1 and on in chosen and conflict['field'] not in tied:
            texts = one_page.setdefault(conflict['field'], [])
            folded = {' '.join(str(t).casefold().split()) for t in texts}  # 'Black' and 'black' are one value
            for claim in claims:
                if (key := ' '.join(str(claim['value']).casefold().split())) not in folded:
                    texts.append(claim['value'])
                    folded.add(key)
        else:
            kept.append(conflict)
    return kept, one_page

def _same_on_each_page(conflicts, field, observed=()):
    """The values of a field when every page printing it prints the same ones (a table repeated on two pages),
    in printed order; None when the pages differ. observed: (field, fact, page) of every reading."""
    of_field = [c for c in conflicts if c['field'] == field]
    claims = [claim for c in merge_conflicts(of_field, observed) for claim in c['claims']]
    pages = {page for claim in claims for page in claim['pages']}
    sets = {frozenset(claim['value'] for claim in claims if page in claim['pages']) for page in pages}
    return [claim['value'] for claim in claims] if claims and len(sets) == 1 else None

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
    )
    observed, tied, tied_other, chosen_pages = [], set(), set(), {}
    ranked, kept, place_conflicts = set(), {}, []  # ranked: a lower source differs on the chosen value's page
    for field in FIELDS:
        chosen = None
        chosen_page = None
        for row, output in rows:
            value = row.get(field)
            if (
                not value
                or is_ditto(value.get('value'))
                or (field == 'depth' and nonnumeric_depth(value))
                or (field == 'spacing' and is_repeat_span(value.get('value')))
            ):
                continue
            if field == 'quantity' and isinstance(value.get('value'), str):
                if count := _count(value['value']):
                    value = dict(
                        value, value=count[0], bound=count[1] or value.get('bound'), per=count[2] or value.get('per')
                    )
            if field in LENGTH_FIELDS and isinstance(value.get('value'), str):
                parsed = parse_length(value['value'], value.get('unit'))
                if parsed is not None:
                    value = dict(value, value=parsed[0], unit='mm', bound=parsed[1] or value.get('bound'))
            observed.append((field, value, output['page']))
            if chosen is None:
                chosen = deepcopy(value)
                chosen_page, chosen_rank = output['page'], output_level(output)
                chosen_pages[field] = chosen_page
            elif field in ('edge_spacing', 'spacing', 'quantity') and not _same_place(chosen, value):
                # a value printed at another place (a null condition is its own place) is kept there, not a conflict
                level = output_level(output)
                if conflict := _at_place(record, field, value, output['page'], level, kept):
                    place_conflicts.append(conflict)
            elif not _same(chosen, value, field):
                # material, finish and color too (engineer): the higher source wins with a question, the same
                # level is null with a question, and values printed on one page are joined below - only values of
                # one source: a lower source on the same page is a question, the higher one kept (2.1)
                pages_apart = _append_conflict(record, field, chosen, value, chosen_page, output['page'])
                if pages_apart and output_level(output) == chosen_rank:
                    tied.add(field)  # the same source level on two pages: no value, a question
                elif output_level(output) != chosen_rank:
                    ranked.add(field)
            else:
                chosen.setdefault('evidence', []).extend(
                    e for e in value.get('evidence', []) if e not in chosen['evidence']
                )
        record[field] = chosen
        if chosen is None:
            record['missing_information'].append(field)
    other_pages = {}
    for row, output in rows:
        record['conflicts'] += row.get('conflicts', [])
        extras = list(row.get('other', {}).items())
        if nonnumeric_depth(row.get('depth')):
            extras.append(('length', row['depth']))
        for name, value in extras:
            name = field_name(name)
            if is_ditto(value.get('value')):
                continue
            observed.append((name, value, output['page']))
            if name not in record['other']:
                record['other'][name] = deepcopy(value)
                other_pages[name] = output['page'], output_level(output)
                chosen_pages[name] = output['page']
            elif not _same(record['other'][name], value, name) and not (
                name in ('edge_spacing', 'spacing', 'quantity') and not _same_place(record['other'][name], value)
            ):
                first, page = record['other'][name], other_pages[name][0]
                if _append_conflict(record, name, first, value, page, output['page']):
                    if output_level(output) == other_pages[name][1]:
                        tied_other.add(name)
                elif output_level(output) != other_pages[name][1]:
                    ranked.add(name)
            else:
                first = record['other'][name]
                first.setdefault('evidence', []).extend(
                    e for e in value.get('evidence', []) if e not in first['evidence']
                )
        record['systems'] = sorted(set(record['systems']) | set(row.get('system') or []))
        record['occurrences'].append(
            dict(
                page=output['page'],
                detail_id=output['detail_id'],
                occurrence_id=row.get('occurrence_id'),
                label=row['label'],
                view_type=output.get('view_type'),
                detail_title=output.get('title'),
                size=_one_size(
                    [
                        None if _names_depth(row.get('depth') or {}) else row.get('depth'),
                        *(row.get('other', {}).get(n) for n in SIZE_PROPERTIES),
                    ]
                ),
            )
        )
        record['sources'] += [s for s in row['sources'] if s not in record['sources']]
        record['missing_information'] += [
            m for m in row['missing_information'] if m not in FIELDS and m not in record['missing_information']
        ]
    # A real conflict is one field with two values on two pages (engineer): values differing on one page (rows of
    # one table, a glass variation each) are all kept, 'a | b', with no question.
    # The same values printed on each page (one table repeated on two pages) are no conflict: all kept, 'a | b'.
    for name in sorted(tied | tied_other):
        if values := _same_on_each_page(record['conflicts'], name, observed):
            tied.discard(name)
            tied_other.discard(name)
            record['conflicts'] = [c for c in record['conflicts'] if c['field'] != name]
            evidence = [e for field, fact, _ in observed if field == name for e in fact.get('evidence', [])]
            joined = dict(
                value=' | '.join(values),
                unit=None,
                evidence=list({json.dumps(e, sort_keys=True): e for e in evidence}.values()),
            )
            if name in FIELDS:
                record[name] = joined
            else:
                record['other'][name] = joined
    taken = {**{f: record[f] for f in FIELDS}, **record['other']}
    chosen_pages = {name: claim_pages(taken.get(name) or {}, page) for name, page in chosen_pages.items()}
    record['conflicts'], one_page = _one_page(record['conflicts'], chosen_pages, tied | tied_other | ranked)
    # values at another place: those of one source level on two pages are none, with their question
    for field, entries in kept.items():
        record['places'][field] = [entry['fact'] for entry in entries if not entry['tied']]
    record['conflicts'] += place_conflicts
    for name, texts in one_page.items():
        evidence = [e for field, fact, _ in observed if field == name for e in fact.get('evidence', [])]
        joined = dict(
            value=' | '.join(texts),
            unit=None,
            evidence=list({json.dumps(e, sort_keys=True): e for e in evidence}.values()),
        )
        if name in FIELDS:  # a same-level conflict with another page still gives no value (tied, below)
            record[name] = joined
            record['missing_information'] = [m for m in record['missing_information'] if m != name]
        elif name in record['other']:
            record['other'][name] = joined
    for name in tied:
        record[name] = None
    for name in tied_other:
        del record['other'][name]
    record['printed_role'] = _printed_role(record, rows)
    if any(r['evidence_status'] == 'explicit' for r, _ in rows):
        record['evidence_status'] = 'explicit'
    record['conflicts'] = merge_conflicts(record['conflicts'], observed)
    return record

def _offset_depth(article, rows):
    """depth, when none is stated in print: 2 x |edge offset| (engineer), from the offsets printed with the
    article's edge values, in mm. A printed offset of 0 gives
    a depth of 0 (published with a question); no printed offset gives no depth. Different results keep the
    depth of the first source (table, profile sheet, detail, rest) and are a conflict; two from the same source
    level give no depth."""
    if article.get('depth'):  # a depth stated in print is used as it is (engineer)
        return
    depths = {}
    for row, output in sorted(rows, key=lambda pair: output_level(pair[1])):
        edge = row.get('edge_spacing') or {}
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

SIZE_PROPERTIES = knowledge('printed_size')['size_properties']
BESIDE_SHAPE = 'printed_size'  # the size printed beside the drawn shape (reading.md); older readings: field_aliases

def _size_key(fact):
    """A printed length as (mm,) or (min, max) - '5', '6-7 mm', '5 – 7', [6, 7], 'Ø8' -; None when the value is
    not a printed length."""
    if not fact or fact.get('value') is None:
        return None
    value = fact['value']
    if isinstance(value, str):  # a diameter is its size: 'Ø8' is 8 (engineer)
        value = value.strip().lstrip('Øø⌀').strip()
    found = length_key(value, fact.get('unit'))
    if found is None or len(found[0]) > 2 or any(n < 0 for n in found[0]):
        return None
    return found[0]

def _page_sizes(fact):
    """The sizes of one fact: its size, or each size of sizes printed on one page ('12 mm | 16 mm')."""
    if (key := _size_key(fact)) is not None:
        return [key]
    value = (fact or {}).get('value')
    if isinstance(value, str) and ' | ' in value:
        keys = [_size_key(dict(fact, value=part)) for part in value.split(' | ')]
        return keys if all(keys) else []
    return []

def _size_text(key):
    return ' – '.join(f'{n:g}' for n in key) + ' mm'

def _sizes(facts):
    sizes = {}
    for fact in facts:
        if (key := _size_key(fact)) is not None:
            kept = sizes.setdefault(key, dict(fact=fact, evidence=[]))
            for item in fact.get('evidence', []):
                if item not in kept['evidence']:
                    kept['evidence'].append(item)
    return sizes

def _size_fact(key, bound=None, **extra):
    """A size key ((value,) or (min, max) in mm) as a fact; a range is an interval."""
    return dict(
        value=list(key) if len(key) == 2 else key[0], unit='mm', bound='interval' if len(key) == 2 else bound, **extra
    )

def _one_size(facts):
    """The size a detail prints for an article, when it prints exactly one."""
    sizes = _sizes(facts)
    return _size_fact(next(iter(sizes))) if len(sizes) == 1 else None

def _size_conflicts_once(article):
    """The same sizes read under several names (constraint, shape, shape_size) are one conflict."""

    def claimed(conflict):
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
    words = '|'.join(map(re.escape, knowledge('printed_size')['depth_markers']))
    texts = [e.get('text') or '' for e in fact.get('evidence') or []] + [fact.get('source_header') or '']
    return any(re.search(rf'(?<![^\W\d_])(?:{words})(?![^\W\d_])', t, re.I) for t in texts)

def _within(key, keys):
    """A size equal to one of keys, or inside one of their ranges: the same size as printed there (engineer)."""
    return any(key == k or (len(k) == 2 and all(k[0] <= n <= k[1] for n in key)) for k in keys)

def _printed_constraint(article, rows=()):
    """The size printed on the part that limits its use, as a number or [min, max]: a gasket's "5 mm", a range
    "6-7 mm", "Ø8", a bare size read as depth. A depth whose printed text names it a depth stays the depth
    (engineer); 2 x |edge offset| is used only when none is (_offset_depth). Size properties:
    knowledge/printed_size.json.

    Only a table or a single profile (profile sheet) gives it (engineer); a size read only in an assembly drawing
    stays in other. In each source the size printed beside the drawn shape (printed_size) comes before any other
    size, such as one in the printed name. The table wins: a profile sheet's size equal to it, or inside its
    range, agrees; another one is a question. Different sizes of one level on two pages give none, with a
    question, unless each page prints the same ones; sizes printed on one page are all kept, 'a | b'."""
    candidates = [(name, value) for name, value in article['other'].items() if name in SIZE_PROPERTIES]
    depth = article.get('depth')
    if _size_key(depth) is None or not _names_depth(depth):  # a bare size read as depth is a size
        if depth and _size_key(depth) is None and isinstance(depth.get('value'), str):  # sizes of one page, 'a | b'
            article['other'].setdefault('size', depth)  # kept as printed, never lost
        candidates.append(('depth', depth))
        article['depth'] = None
        article['conflicts'] = [
            dict(c, field='constraint') if c['field'] == 'depth' else c for c in article['conflicts']
        ]
    level = page_levels(output for _, output in rows)
    # Each size with its source level, the pages printing it at that level (rule 2.1) and whether it is printed
    # beside the drawn shape.
    entries = []
    for name, fact in candidates:
        if not fact:
            continue
        pages = [e.get('page') for e in fact.get('evidence') or []] or [None]
        rank = min(level.get(page, DRAWING) for page in pages)
        if rank == DRAWING:  # an assembly drawing never gives the constraint: the size stays in other
            if name == 'depth':
                article['other'].setdefault('size', fact)
            continue
        on = sorted({page for page in pages if level.get(page, DRAWING) == rank}, key=lambda p: (p is None, p or 0))
        entries += [(key, rank, on, fact, name == BESIDE_SHAPE) for key in _page_sizes(fact)]
    for rank in {entry[1] for entry in entries}:  # the size beside the shape first, in each source
        if any(entry[4] for entry in entries if entry[1] == rank):
            entries = [entry for entry in entries if entry[1] != rank or entry[4]]
    if not entries:
        return
    best = min(entry[1] for entry in entries)
    top = [entry for entry in entries if entry[1] == best]
    top_keys = list(dict.fromkeys(entry[0] for entry in top))
    by_page = defaultdict(set)
    for key, _, pages, *_ in top:
        for page in pages:
            by_page[page].add(key)
    same_everywhere = len({frozenset(keys) for keys in by_page.values()}) == 1
    # A size conflict left on a higher source level (two tables disagree) leaves no size to take.
    blocked = any(
        level.get(int(page), DRAWING) < best
        for c in article['conflicts']
        if c['field'] in ('constraint', 'depth', *SIZE_PROPERTIES)
        for claim in c['claims']
        for page in claim['pages']
    )
    evidence = list(
        {json.dumps(e, sort_keys=True): e for *_, fact, _ in top for e in fact.get('evidence') or []}.values()
    )
    if not blocked and len(top_keys) == 1:  # one size at the best level: it wins
        fact = top[0][3]
        joined = isinstance(fact.get('value'), str) and ' | ' in fact['value']
        article['constraint'] = (
            dict(fact, evidence=evidence)  # one size read from sizes printed on one page
            if joined
            else _size_fact(top_keys[0], fact.get('bound') or 'exact', evidence=evidence)
        )
    elif not blocked and same_everywhere:  # sizes printed on one page, or the same ones on each page (rule 7.2)
        printed = [fact for *_, fact, _ in top if isinstance(fact.get('value'), str) and ' | ' in fact['value']]
        text = (
            printed[0]['value']
            if len(printed) == 1 and len(top) == len(top_keys)
            else ' | '.join(map(_size_text, top_keys))
        )
        article['constraint'] = dict(value=text, unit=None, evidence=evidence)
    # A question: a lower source printing another size, or the best level printing different sizes on two pages.
    others = [entry for entry in entries if entry[1] > best and not _within(entry[0], top_keys)]
    if others or not same_everywhere:
        pages = defaultdict(set)
        for key, _, on, *_ in top + others:
            pages[key].update(p for p in on if p is not None)
        claims = [
            (_size_fact(key, evidence=[dict(page=p) for p in sorted(found)]), None) for key, found in pages.items()
        ]
        if conflict := find_conflict('constraint', claims):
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
    """'VE 116' is the article 'VE116' when the joined form is printed elsewhere in the document."""
    ids = {row['profile_id'] for output in outputs for row in output['article_database'] if row['profile_id']}
    joined = {re.sub(r'\s+', '', i): i for i in ids if not re.search(r'\s', i)}
    return {i: joined[re.sub(r'\s+', '', i)] for i in ids if re.search(r'\s', i) and re.sub(r'\s+', '', i) in joined}

def _count(value):
    """A printed count as (value, bound, per): '2 per transom', 'min 2', a range '2-4 per side' ([2, 4],
    'interval'); None when the text is not a count (a rule)."""
    if count := parse_count(value):
        return float(count[0]), count[1], count[2]
    if found := count_range(value):
        return found[0], 'interval', found[1]
    return None

def _quantity_text(article):
    """A count printed as text ('2 per transom', '2-4') is the quantity; a rule ('As per grids') is a rule, kept
    in other.quantity_rule wherever it is printed (the article's value, another place, other.quantity): the
    quantity stays null (no rule is applied) and is not asked for, the rule being what is printed."""
    rules = []
    core = article.get('quantity')
    if core and isinstance(core.get('value'), str):
        if count := _count(core['value']):
            article['quantity'] = dict(core, value=count[0], bound=count[1] or core.get('bound'), per=count[2])
        else:
            rules.append(core)
            article['quantity'] = None
    places = (article.get('places') or {}).get('quantity') or []
    rules += [fact for fact in places if isinstance(fact.get('value'), str) and _count(fact['value']) is None]
    if places:
        article['places']['quantity'] = [fact for fact in places if not any(fact is rule for rule in rules)]
    extra = article['other'].pop('quantity', None)
    count = extra and _count(extra.get('value'))
    if count and article.get('quantity') is None:
        article['quantity'] = dict(
            extra, value=count[0], bound=count[1] or extra.get('bound'), per=count[2], per_article=None
        )
        article['quantity']['per_occurrence_id'] = None
    elif extra and not count:
        rules.append(extra)
    if rules:
        texts = list({' '.join(str(r['value']).casefold().split()): r for r in rules}.values())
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
    rule = deepcopy(candidates[0][1])
    for name, fact in candidates:
        if fact['value'] == rule['value']:
            rule['evidence'] += [e for e in fact.get('evidence', []) if e not in rule['evidence']]
            del other[name]
    other['length_rule'] = rule
    moved = {name for name, _ in candidates}
    article['conflicts'] = [dict(c, field='length_rule') if c['field'] in moved else c for c in article['conflicts']]

def _numbered_role(article, rows):
    """A part with a printed article number is never the infill itself (glass, panel...).

    Its role comes from the details where it is read as a part; when none exists it is
    'other'. Any infill reading is kept in other.model_role for the engineer to confirm or classify."""
    banned = unnumbered_roles()
    if not article['profile_id']:
        return
    ordered = sorted(rows, key=lambda pair: _rank(pair[0]))
    read = [row['profile_role'] for row, _ in ordered if row['profile_role'] in banned]
    if not read:
        return
    read_as = read[0]
    evidence = [_detail_ref(output) for row, output in ordered if row['profile_role'] == read_as]
    parts = {row['profile_role'] for row, _ in rows} - set(banned) - {'other'}
    if article['profile_role'] in banned:
        article['profile_role'] = 'other'
    if article['profile_role'] == 'other' and len(parts) <= 1:  # a tie between parts keeps its own clarification
        article['role_clarification'] = (
            f"numbered article read as '{read_as}'; a printed article is a part "
            f"used with the {read_as}, not the {read_as} itself - class to be confirmed"
        )
    article['other']['model_role'] = dict(
        value=read_as, condition='numbered article cannot be the infill itself', evidence=evidence
    )
    if len(parts) <= 1:
        # The infill reading is the only disagreement, and it is kept in model_role instead.
        article['conflicts'] = [c for c in article['conflicts'] if c['field'] != 'profile_role']

def numbered_role_questions(article_db):
    """One open question per numbered article whose model role was the infill itself."""
    questions = []
    for article in article_db.get('articles', []):
        read = (article.get('other') or {}).get('model_role')
        if (
            not article.get('profile_id')
            or not read
            or read.get('condition') != 'numbered article cannot be the infill itself'
        ):
            continue
        pages = sorted({e['page'] for e in read.get('evidence', []) if e.get('page') is not None})
        kept = article['profile_role']
        message = (
            f"{article['profile_id']} ({article.get('label')}): read as '{read['value']}', but a numbered "
            f"article is a part, not the {read['value']} itself. "
            + (f"Using '{kept}' from its other details; confirm." if kept != 'other' else 'Which class is it?')
        )
        questions.append(
            dict(
                category='numbered_article_role',
                message=message,
                provenance=dict(pdf_page=pages[0] if pages else None, pages=pages),
            )
        )
    return questions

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

def build(catalogue, outputs):
    """(article_db, assembly_db) for one catalogue, validated against the deliverable contract."""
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
        _numbered_role(article, grouped[key])
        _quantity_text(article)
        _length_rule(article)
        _printed_constraint(article, grouped[key])
        _offset_depth(article, grouped[key])
        _size_conflicts_once(article)
        for field in FIELDS:
            extra, core = article['other'].get(field), article.get(field)
            if extra and core and extra['value'] == core['value']:
                del article['other'][field]
    labels = {a['label'] for a in articles}
    assemblies = []
    for output in outputs:
        for item in output['assembly_database']:
            item = deepcopy(item)
            for participant in item['participants']:
                participant['article'] = aliases.get(participant['article'], participant['article'])
            fastener = item.get('fastener_assigned')
            if fastener and fastener.get('article_id') in aliases:
                fastener['article_id'] = aliases[fastener['article_id']]
            assemblies.append(dict(item, catalogue=catalogue, detail_title=output.get('title')))
    # A participant without a printed ID is named by its label; keep it resolvable in the Article DB.
    missing = (
        {p['article'] for a in assemblies for p in a['participants']} - labels - {a['profile_id'] for a in articles}
    )
    if missing:
        raise ValueError(f'Assembly participants missing from the Article DB: {sorted(missing)}')
    return validate_deliverables(
        dict(catalogue=catalogue, articles=articles), dict(catalogue=catalogue, assemblies=assemblies)
    )
