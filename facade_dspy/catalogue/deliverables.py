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
from facade_dspy.catalogue.conflicts import CLAIM, claim_conflict, conflict_text, consolidate_conflicts, is_ditto
from facade_dspy.catalogue.lengths import LENGTH_FIELDS, comparison_key, is_repeat_span
from facade_dspy.contracts.schema import validate_deliverables
from facade_dspy.knowledge.rules import knowledge, label_words
from facade_dspy.knowledge.numbers import parse_length
from facade_dspy.catalogue.scope import non_curtain_wall, page_share, parse_count, is_quantity_rule, unnumbered_roles

FIELDS = ('depth', 'edge_spacing', 'spacing', 'quantity', 'material', 'finish', 'color')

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
        if field in LENGTH_FIELDS and 'value' in fields:
            fields['value'] = comparison_key(
                field, fields['value'], fields.pop('unit', None), fields.pop('bound', None)
            )
        return fields

    return comparable(a) == comparable(b)

def _rank(row):
    return 0 if row['evidence_status'] == 'explicit' else 1

def _source(output):
    """Where an article's own values are read first: its table, then a profile sheet (the article drawn alone, or
    any drawing on a page of profile drawings), then the drawings it appears in."""
    if output.get('view_type') == 'table':
        return 0
    return 1 if output.get('view_type') == 'profile_2d' or output.get('profile_sheet') else 2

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
    if text := conflict_text(left, right, left_page, right_page):
        record['conflicts'].append(f'{field}: {text}')
    return bool(text)

def _place(fact):
    return tuple(label_words(fact.get(k)) for k in ('condition', 'rail', 'datum'))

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
    named = [(_source(output), _role_text(row), output['page']) for row, output in rows if _source(output) < 2]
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

def _one_page(conflicts):
    """(conflicts between pages, {field: [values]} of conflicts whose values are all printed on one page)."""
    kept, one_page = [], {}
    for line in conflicts:
        field, _, body = line.partition(': ')
        claims = [CLAIM.fullmatch(part) for part in body.split(' | ')]
        if all(claims) and len({c[2] for c in claims}) == 1 and ',' not in claims[0][2]:
            texts = one_page.setdefault(field, [])
            texts += [c[1] for c in claims if c[1] not in texts]
        else:
            kept.append(line)
    return kept, one_page

def _merge(rows):
    rows = sorted(rows, key=lambda pair: (_source(pair[1]), _rank(pair[0])))  # source order first (engineer)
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
    observed, tied, tied_other = [], set(), set()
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
                count = parse_count(value['value'])
                if count is not None:
                    value = dict(
                        value,
                        value=float(count[0]),
                        bound=count[1] or value.get('bound'),
                        per=count[2] or value.get('per'),
                    )
            if field in LENGTH_FIELDS and isinstance(value.get('value'), str):
                parsed = parse_length(value['value'], value.get('unit'))
                if parsed is not None:
                    value = dict(value, value=parsed[0], unit='mm', bound=parsed[1] or value.get('bound'))
            observed.append((field, value, output['page']))
            if chosen is None:
                chosen = deepcopy(value)
                chosen_page, chosen_rank = output['page'], _source(output)
            elif field in ('edge_spacing', 'spacing', 'quantity') and _place(chosen) != _place(value):
                # a value printed at another place (a null condition is its own place) is kept there, not a conflict
                record['places'].setdefault(field, []).append(deepcopy(value))
            elif not _same(chosen, value, field):
                if field in ('material', 'finish', 'color'):  # each wording as printed ('EPDM | rubber')
                    if str(value['value']).casefold() not in str(chosen['value']).casefold().split(' | '):
                        chosen['value'] = f"{chosen['value']} | {value['value']}"
                    chosen.setdefault('evidence', []).extend(value.get('evidence', []))
                else:
                    printed = _append_conflict(record, field, chosen, value, chosen_page, output['page'])
                    if printed and _source(output) == chosen_rank:  # same source level: no value (engineer)
                        tied.add(field)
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
                other_pages[name] = output['page'], _source(output)
            elif not _same(record['other'][name], value, name) and not (
                name in ('edge_spacing', 'spacing', 'quantity') and _place(record['other'][name]) != _place(value)
            ):
                kept, page = record['other'][name], other_pages[name][0]
                if (
                    _append_conflict(record, name, kept, value, page, output['page'])
                    and _source(output) == other_pages[name][1]
                ):
                    tied_other.add(name)
            else:
                kept = record['other'][name]
                kept.setdefault('evidence', []).extend(
                    e for e in value.get('evidence', []) if e not in kept['evidence']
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
    record['conflicts'], one_page = _one_page(record['conflicts'])
    for name, texts in one_page.items():
        evidence = [e for field, fact, _ in observed if field == name for e in fact.get('evidence', [])]
        joined = dict(
            value=' | '.join(texts),
            unit=None,
            evidence=list({json.dumps(e, sort_keys=True): e for e in evidence}.values()),
        )
        if name in FIELDS:
            tied.discard(name)
            record[name] = joined
            record['missing_information'] = [m for m in record['missing_information'] if m != name]
        elif name in record['other']:
            tied_other.discard(name)
            record['other'][name] = joined
    for name in tied:
        record[name] = None
    for name in tied_other:
        del record['other'][name]
    record['printed_role'] = _printed_role(record, rows)
    if any(r['evidence_status'] == 'explicit' for r, _ in rows):
        record['evidence_status'] = 'explicit'
    record['conflicts'] = consolidate_conflicts(record['conflicts'], observed)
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
    for row, output in sorted(rows, key=lambda pair: _source(pair[1])):
        edge = row.get('edge_spacing') or {}
        reference = edge.get('edge_reference') or {}
        raw = reference.get('offset')
        if type(raw) not in (int, float):
            continue
        parsed = parse_length(abs(raw), reference.get('offset_unit') or edge.get('unit') or 'mm')
        if parsed is None:
            continue
        evidence = depths.setdefault(round(2 * parsed[0], 6), (output['page'], [], _source(output)))[1]
        evidence.extend(e for e in edge.get('evidence', []) if e not in evidence)
    ranks = [rank for _, _, rank in depths.values()]
    if depths and ranks.count(ranks[0]) == 1:  # two depths from the same source level: none (engineer)
        value, (_, evidence, _) = next(iter(depths.items()))
        article['depth'] = dict(value=value, unit='mm', evidence=evidence)
        article['missing_information'] = [m for m in article['missing_information'] if m != 'depth']
    if len(depths) > 1:
        claims = [(dict(value=value, unit='mm'), page) for value, (page, _, _) in depths.items()]
        if text := claim_conflict(claims):
            article['conflicts'].append(f'depth: {text}')

SIZE_PROPERTIES = knowledge('printed_size')['size_properties']

def _size_key(fact):
    """A printed length as (mm,) or (min, max); None when the value is not a printed length."""
    if not fact or fact.get('value') is None:
        return None
    values = fact['value'] if isinstance(fact['value'], list) else [fact['value']]
    # A diameter is its size: 'Ø8' is 8 (engineer).
    parsed = [
        parse_length(str(v).strip().lstrip('Øø⌀').strip() if isinstance(v, str) else v, fact.get('unit'))
        for v in values
    ]
    if not parsed or len(parsed) > 2 or any(p is None or p[0] < 0 for p in parsed):
        return None
    return tuple(p[0] for p in parsed)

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
        claims = [CLAIM.fullmatch(part) for part in conflict.partition(': ')[2].split(' | ')]
        keys = [c and _size_key(dict(value=c[1])) for c in claims]
        return frozenset(keys) if all(keys) else None

    seen, kept = set(), []
    for conflict in sorted(article['conflicts'], key=lambda c: not c.startswith('constraint:')):
        if (keys := claimed(conflict)) is None or keys not in seen:
            kept.append(conflict)
        seen.add(keys)
    article['conflicts'] = [c for c in article['conflicts'] if c in kept]

def _names_depth(fact):
    """The printed text of the value names it a depth ('Depth 50 mm'), so it is a stated depth (engineer)."""
    words = '|'.join(map(re.escape, knowledge('printed_size')['depth_markers']))
    texts = [e.get('text') or '' for e in fact.get('evidence') or []] + [fact.get('source_header') or '']
    return any(re.search(rf'(?<![^\W\d_])(?:{words})(?![^\W\d_])', t, re.I) for t in texts)

def _printed_constraint(article, rows=()):
    """Every size printed on the part that limits its use goes to constraint, as a number or [min, max]: a
    gasket's "5 mm", a range "6-7 mm", "Ø8", a bare size read as depth. A depth whose printed text names it a
    depth stays the depth (engineer); 2 x |edge offset| is used only when none is (_offset_depth). Size
    properties: knowledge/printed_size.json. The size comes in source order (engineer: table, single component,
    assembly, rest): different sizes keep the first source's, with a conflict; two from the same source level,
    or a conflict left in a higher source, give none. Sizes printed on one page (rows of one table) are all kept."""
    candidates = [article['other'].get(name) for name in SIZE_PROPERTIES]
    depth = article.get('depth')
    if _size_key(depth) is None or not _names_depth(depth):  # a bare size read as depth is a constraint
        if depth and _size_key(depth) is None and isinstance(depth.get('value'), str):  # sizes of one page, 'a | b'
            article['other'].setdefault('size', depth)  # kept as printed, never lost
        candidates.append(depth)
        article['depth'] = None
        article['conflicts'] = [
            'constraint:' + c[len('depth:') :] if c.startswith('depth:') else c for c in article['conflicts']
        ]
    # The source level of a page: the best kind of output read on it (table 0, single component 1, the rest 2).
    level = {}
    for _, output in rows:
        level[output['page']] = min(level.get(output['page'], 2), _source(output))

    def rank(evidence):
        return min((level.get(e.get('page'), 2) for e in evidence), default=2)

    sizes = _sizes(candidates)
    if sizes:
        best = min(rank(found['evidence']) for found in sizes.values())
        first = [k for k, found in sizes.items() if rank(found['evidence']) == best]
        # A size conflict left on a higher source level (two tables disagree) leaves no size to take.
        size_fields = ('constraint', 'depth', *SIZE_PROPERTIES)
        blocked = any(
            level.get(int(page), 2) < best
            for c in article['conflicts']
            if c.partition(':')[0] in size_fields
            for page in re.findall(r'\bp(\d+)\b', c)
        )
        if len(first) == 1 and not blocked:
            found = sizes[first[0]]
            article['constraint'] = _size_fact(
                first[0], found['fact'].get('bound') or 'exact', evidence=found['evidence']
            )
    joined = [c for c in candidates if c and isinstance(c.get('value'), str) and ' | ' in c['value']]
    if not sizes and len(joined) == 1:  # sizes printed on one page (rows of one table): all of them, 'a | b'
        article['constraint'] = joined[0]
    if len(sizes) > 1:
        claims = [(_size_fact(key), (found['evidence'] or [{}])[0].get('page')) for key, found in sizes.items()]
        if text := claim_conflict(claims):
            article['conflicts'].append(f'constraint: {text}')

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

def _quantity_text(article):
    """A count printed as text ('2 per transom') is the quantity; a rule ('As per grids') is a rule."""
    core = article.get('quantity')
    if core and isinstance(core.get('value'), str) and parse_count(core['value']) is None:
        article['other'].setdefault(
            'quantity_rule', {k: v for k, v in core.items() if k not in ('per', 'per_article', 'per_occurrence_id')}
        )
        article['quantity'] = None
        if 'quantity' not in article['missing_information']:
            article['missing_information'].append('quantity')
    extra = article['other'].get('quantity')
    if not extra:
        return
    count = parse_count(extra.get('value'))
    if count is not None:
        if article.get('quantity') is None:
            article['quantity'] = dict(
                extra,
                value=float(count[0]),
                bound=count[1] or extra.get('bound'),
                per=count[2],
                per_article=None,
                per_occurrence_id=None,
            )
            article['missing_information'] = [m for m in article['missing_information'] if m != 'quantity']
        del article['other']['quantity']
    elif is_quantity_rule(extra.get('value')) or isinstance(extra.get('value'), str):
        article['other'].setdefault('quantity_rule', extra)
        del article['other']['quantity']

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
    moved = tuple(f'{name}: ' for name, _ in candidates)
    article['conflicts'] = [
        ('length_rule: ' + c.split(': ', 1)[1]) if c.startswith(moved) else c for c in article['conflicts']
    ]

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
        article['conflicts'] = [c for c in article['conflicts'] if not c.startswith('profile_role:')]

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
            article['conflicts'] = [c for c in article['conflicts'] if not c.startswith(('scope:', 'model_role:'))]
        else:
            article['conflicts'] = [c for c in article['conflicts'] if not c.startswith('model_role:')]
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
