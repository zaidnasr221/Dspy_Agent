"""Catalogue deliverables of the classification process.

ARTICLE DB : one record per article (profile_id) across the whole catalogue, with
             profile_id, profile_role, depth, edge_spacing, spacing, quantity, material, finish,
             color and all else found ('other'); every value keeps its evidence.
ASSEMBLY DB: every verified relation (clamped, bonded, fixed, supported, movement, insertion,
             other + clarification) with fastener_assigned for 'fixed' only.

Built only from validated per-detail outputs, so nothing here is new extraction: it is the
merge of what each detail proved. Disagreeing values are never averaged or chosen silently:
every other value is listed in 'conflicts' with its page; the article's role and type are left unresolved
on a conflict, and the article table hides any other conflicted value.
"""

import re
from collections import defaultdict
from copy import deepcopy
from facade_dspy.catalogue.articles import _field_name
from facade_dspy.catalogue.conflicts import claim_conflict, conflict_text, consolidate_conflicts, is_ditto
from facade_dspy.catalogue.lengths import LENGTH_FIELDS, comparison_key, is_repeat_span
from facade_dspy.contracts.schema import validate_deliverables, ReviewView
from facade_dspy.knowledge.rules import classes, knowledge, label_words, head_class
from facade_dspy.catalogue.assembly import most_specific
from facade_dspy.knowledge.numbers import length_units, parse_length
from facade_dspy.catalogue.scope import non_curtain_wall, page_share, parse_count, is_quantity_rule, unnumbered_roles

FIELDS = ('depth', 'edge_spacing', 'spacing', 'quantity', 'material', 'finish', 'color')


def _review_value(fact):
    if not fact or fact.get('value') is None:
        return None
    value = fact['value']
    values = value if isinstance(value, list) else [value]
    text = '-'.join(str(int(item)) if isinstance(item, float) and item.is_integer() else str(item) for item in values)
    if fact.get('unit'):
        text += ' ' + fact['unit']
    prefix = {'maximum': 'max ', 'minimum': 'min '}.get(fact.get('bound'), '')
    text = prefix + text
    if fact.get('condition'):
        text += ' (' + fact['condition'] + ')'
    return text


def review_view(article_db, assembly_db):
    """Project the two databases into the fixed, evidence-free reviewer contract."""
    articles = []
    for article in article_db['articles']:
        profile_id = article['profile_id']
        if profile_id is None:
            continue
        role = article['profile_role']
        role = role if role in classes() else 'other'
        record = dict(profile_id=profile_id, profile_role=role, article_type=article['article_type'])
        for field in FIELDS:
            record[field] = _review_value(article.get(field))
            if field == 'depth':
                record['constraint'] = _review_value(article.get('constraint'))
        if article['article_type'] != 'piece':
            record['edge_spacing'] = record['spacing'] = None
        record['other'] = {
            key: _review_value(value)
            for key, value in article.get('other', {}).items()
            if key not in ('material', 'finish', 'color') and _review_value(value) is not None
        }
        label = article.get('role_clarification') or (article.get('label') if role == 'other' else None)
        if label:
            record['other']['label'] = label
        record['pages'] = sorted({item['page'] for item in article['occurrences']})
        record['relations'] = []
        for assembly in assembly_db['assemblies']:
            for position, participant in enumerate(assembly['participants']):
                if participant['article'] != profile_id:
                    continue
                relation = assembly['relation']
                if relation == 'other':
                    relation += ': ' + assembly['relation_clarification']
                item = dict(relation=relation, role=participant['role'])
                item['with'] = [p['article'] for i, p in enumerate(assembly['participants']) if i != position]
                fastener = assembly.get('fastener_assigned')
                if (
                    assembly['relation'] == 'fixed'
                    and fastener
                    and (fastener.get('article_id') or fastener.get('type'))
                ):
                    item['fastener'] = fastener.get('article_id') or fastener.get('type')
                item['page'] = assembly['page']
                if assembly.get('system_part'):
                    item['system'] = assembly['system_part']
                record['relations'].append(item)
        if article.get('conflicts'):
            record['conflicts'] = list(article['conflicts'])
        articles.append(record)
    result = dict(catalogue=article_db['catalogue'], articles=articles)
    ReviewView.model_validate(result)
    return result


def _key(row, output):
    if row['profile_id']:
        return 'id:' + row['profile_id']
    # A part without a printed ID cannot be matched across details: it stays its own record.
    return f"local:{output['detail_id']}:{row['occurrence_id'] or row['label']}"


def _same(a, b, field):
    def comparable(fact):
        fields = {k: v for k, v in (fact or {}).items() if k != 'evidence' and v is not None}
        if field in LENGTH_FIELDS and 'value' in fields:
            fields['value'] = comparison_key(
                field, fields['value'], fields.pop('unit', None), fields.pop('bound', None)
            )
        return fields

    return comparable(a) == comparable(b)


def _rank(row):
    return 0 if row['evidence_status'] == 'explicit' else 1


def nonnumeric_depth(fact):
    """A depth that is not a printed number: a symbol or a rule. A printed range [min, max] is numeric; it is
    the article's constraint, not its depth (_printed_constraint)."""
    if not fact or fact.get('value') is None:
        return False
    value = fact['value']
    if isinstance(value, list) and len(value) == 2:
        return any(parse_length(v, fact.get('unit')) is None for v in value)
    return type(value) not in (int, float) and parse_length(value, fact.get('unit')) is None


def _append_conflict(record, field, left, right, left_page, right_page):
    if text := conflict_text(left, right, left_page, right_page):
        record['conflicts'].append(f'{field}: {text}')


def _printed_role(row):
    """The row's printed label or description names its role (a whole-word synonym of that class)."""
    spec = classes().get(row['profile_role'])
    if not spec:
        return False
    text = ' ' + ' '.join(label_words(row.get(key)) for key in ('label', 'role_clarification')) + ' '
    return any(f' {label_words(synonym)} ' in text for synonym in spec['synonyms'])


def _supported_role(rows, numbered=False):
    """The article's role across its occurrences: a role its printed wording names beats one read from a
    drawing alone, then the role most occurrences agree on. A tie is a conflict, and a conflict never chooses
    a value: the role is 'other' and the conflict is listed. A numbered article is never the infill itself, so
    an infill reading takes no part (_numbered_role keeps it for the engineer)."""
    scores = {}
    banned = unnumbered_roles() if numbered else ()
    kept = set(most_specific({row['profile_role'] for row, _ in rows}))
    for row, _ in rows:
        role = row['profile_role']
        if role != 'other' and role in kept and role not in banned:
            printed, seen = scores.get(role, (0, 0))
            scores[role] = (printed + _printed_role(row), seen + 1)
    if not scores:
        return 'other'
    best = max(scores.values())
    leaders = [role for role, score in scores.items() if score == best]
    return leaders[0] if len(leaders) == 1 else 'other'


def _merge(rows):
    rows = sorted(rows, key=lambda pair: _rank(pair[0]))
    first, _ = rows[0]
    record = dict(
        profile_id=first['profile_id'],
        profile_role=first['profile_role'],
        role_clarification=first.get('role_clarification'),
        article_type=first['article_type'],
        label=first['label'],
        other={},
        systems=[],
        occurrences=[],
        sources=[],
        conflicts=[],
        missing_information=[],
        evidence_status=first['evidence_status'],
    )
    roles = {r['profile_role']: out['page'] for r, out in reversed(rows) if r['profile_role'] != 'other'}
    roles = {role: roles[role] for role in most_specific(roles)}
    types = {r['article_type']: out['page'] for r, out in reversed(rows) if r['article_type']}
    for field, claims in [('profile_role', roles), ('article_type', types)]:
        if claims:
            first_value, page = next(iter(claims.items()))
            for value, other_page in list(claims.items())[1:]:
                _append_conflict(record, field, {'value': first_value}, {'value': value}, page, other_page)
    if roles:
        chosen = _supported_role(rows, numbered=bool(record['profile_id']))
        if chosen != record['profile_role']:
            record['profile_role'], record['role_clarification'] = chosen, None
        banned = unnumbered_roles() if record['profile_id'] else ()
        tied = sorted(role for role in roles if role not in banned)
        if chosen == 'other' and len(tied) > 1:
            # A tie is left open, and said so: the engineer picks the class.
            record['role_clarification'] = f"readings disagree ({', '.join(tied)}) - class to be confirmed"
            record['missing_information'].append('profile_role')
    # Different printed types are a conflict (listed above), and a conflict never chooses a value.
    record['article_type'] = next(iter(types)) if len(types) == 1 else None
    observed = [
        (field, {'value': row[field]}, output['page'])
        for row, output in rows
        for field, claims in [('profile_role', roles), ('article_type', types)]
        if row[field] in claims
    ]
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
                chosen_page = output['page']
            elif not _same(chosen, value, field):
                _append_conflict(record, field, chosen, value, chosen_page, output['page'])
            else:
                chosen.setdefault('evidence', []).extend(
                    e for e in value.get('evidence', []) if e not in chosen['evidence']
                )
        record[field] = chosen
        if chosen is None:
            record['missing_information'].append(field)
    if record['article_type'] not in (None, 'piece'):
        record['missing_information'] = [
            m for m in record['missing_information'] if m not in ('edge_spacing', 'spacing')
        ]
    other_pages = {}
    for row, output in rows:
        record['conflicts'] += row.get('conflicts', [])
        extras = list(row.get('other', {}).items())
        if nonnumeric_depth(row.get('depth')):
            extras.append(('length', row['depth']))
        for name, value in extras:
            name = _field_name(name)
            if is_ditto(value.get('value')):
                continue
            observed.append((name, value, output['page']))
            if name not in record['other']:
                record['other'][name] = deepcopy(value)
                other_pages[name] = output['page']
            elif not _same(record['other'][name], value, name):
                _append_conflict(record, name, record['other'][name], value, other_pages[name], output['page'])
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
            )
        )
        record['sources'] += [s for s in row['sources'] if s not in record['sources']]
        record['missing_information'] += [
            m for m in row['missing_information'] if m not in FIELDS and m not in record['missing_information']
        ]
    if any(r['evidence_status'] == 'explicit' for r, _ in rows):
        record['evidence_status'] = 'explicit'
    record['conflicts'] = consolidate_conflicts(record['conflicts'], observed)
    return record


def _printed_depth(article, rows):
    if article['depth'] is not None or article['article_type'] not in ('bar', 'piece'):
        return
    sizes = {}
    for row, _ in rows:
        for name, fact in row.get('other', {}).items():
            if _field_name(name) != 'printed_size' or length_units().get((fact.get('unit') or 'mm').lower()) != 1:
                continue
            evidence = [item for item in fact.get('evidence', []) if item['kind'] == 'table']
            if not evidence:
                continue
            parsed = parse_length(fact['value'], fact.get('unit') or 'mm')
            if parsed is None or parsed[0] < 0 or parsed[1] not in (None, 'approx'):
                return
            sources = sizes.setdefault(parsed, [])
            sources.extend(item for item in evidence if item not in sources)
    if len(sizes) == 1:
        (value, bound), evidence = next(iter(sizes.items()))
        article['depth'] = dict(value=value, unit='mm', evidence=evidence)
        if bound:
            article['depth']['bound'] = bound
        article['missing_information'].remove('depth')


def _printed_constraint(article):
    """A size printed beside an article that is not its depth goes to constraint: a parameter's size (gasket,
    seal, tape: "JM132 5 mm") or a printed range of any article ("6-7 mm"), as a number or [min, max]
    (engineering decision; depth is the bar's or piece's own depth). Size properties:
    knowledge/printed_size.json. Different printed sizes are a conflict, never a choice."""
    if article['article_type'] == 'parameter' and 'depth' in article['missing_information']:
        article['missing_information'].remove('depth')  # a parameter has no depth of its own
    candidates = [article['other'].get(name) for name in knowledge('printed_size')['size_properties']]
    depth = article.get('depth')
    depth_conflicts = [c for c in article['conflicts'] if c.startswith('depth:')]
    parameter = article['article_type'] == 'parameter'
    if depth and (parameter or (isinstance(depth.get('value'), list) and not depth_conflicts)):
        # A depth read for a parameter, or a depth printed as a range, is a constraint. A parameter's depth
        # conflict is a constraint conflict, and it stands: no value is chosen.
        candidates.append(depth)
        article['depth'] = None
        if parameter and depth_conflicts:
            article['conflicts'] = [
                'constraint:' + c[len('depth:') :] if c in depth_conflicts else c for c in article['conflicts']
            ]
            return
    sizes = {}
    for fact in candidates:
        if not fact or fact.get('value') is None:
            continue
        values = fact['value'] if isinstance(fact['value'], list) else [fact['value']]
        parsed = [parse_length(v, fact.get('unit')) for v in values]
        if not parsed or len(parsed) > 2 or any(p is None or p[0] < 0 for p in parsed):
            continue  # not a printed length
        key = tuple(p[0] for p in parsed)
        if article['article_type'] != 'parameter' and len(key) == 1:
            continue  # a single size of a bar or piece is its depth (_printed_depth), not a constraint
        kept = sizes.setdefault(key, dict(fact=fact, evidence=[]))
        for item in fact.get('evidence', []):
            if item not in kept['evidence']:
                kept['evidence'].append(item)
    if len(sizes) == 1:
        key, found = next(iter(sizes.items()))
        article['constraint'] = dict(
            value=list(key) if len(key) == 2 else key[0],
            unit='mm',
            bound='interval' if len(key) == 2 else found['fact'].get('bound') or 'exact',
            evidence=found['evidence'],
        )
    elif len(sizes) > 1:
        claims = [
            (
                dict(
                    value=list(key) if len(key) == 2 else key[0], unit='mm', bound='interval' if len(key) == 2 else None
                ),
                (found['evidence'] or [{}])[0].get('page'),
            )
            for key, found in sizes.items()
        ]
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


def _out_of_scope_row(row, output):
    row = deepcopy(row)
    evidence = [dict(page=output['page'], kind='detail', bbox=None, text=output.get('title'))]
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

    Its role comes from the details where it is read as a part (_supported_role); when none exists it is
    'other'. Any infill reading is kept in other.model_role for the engineer to confirm or classify."""
    banned = unnumbered_roles()
    if not article['profile_id']:
        return
    ordered = sorted(rows, key=lambda pair: _rank(pair[0]))
    read = [row['profile_role'] for row, _ in ordered if row['profile_role'] in banned]
    if not read:
        return
    read_as = read[0]
    evidence = [
        dict(page=output['page'], kind='detail', bbox=None, text=output.get('title'))
        for row, output in ordered
        if row['profile_role'] == read_as
    ]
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
    if 'profile_role' not in article['missing_information'] and article['profile_role'] == 'other':
        article['missing_information'].append('profile_role')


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
    head = ' '.join(head.split()).strip(' -:')
    return head or None


def name_unclassed_parts(article_db, article_table, review):
    """A part with no class keeps 'other' through every rule; only in the published deliverables does
    it show the name the catalogue prints for it. It stays 'other' when nothing printed names it, and when
    its name is a known class: such a part was made 'other' by a rule (out of curtain-wall scope, a
    numbered article read as the infill...), whose reason stays in its record."""
    names = {}
    for article in article_db['articles']:
        name = printed_name(article) if article['profile_role'] == 'other' else None
        if name and head_class(name) is None:
            article['profile_role'] = name
            if article.get('profile_id'):
                names[article['profile_id']] = name
    for row in article_table['articles'] + review['articles']:
        if row['profile_role'] == 'other' and row.get('profile_id') in names:
            row['profile_role'] = names[row['profile_id']]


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
        _printed_constraint(article)
        _printed_depth(article, grouped[key])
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
