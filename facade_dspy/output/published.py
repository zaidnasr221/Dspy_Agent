"""The two published deliverables, projected from the internal article database, assembly database and
article table. Conflicts, missing fields and evidence go to questions.json, not into the deliverables."""

import json
import re

from facade_dspy.catalogue.deliverables import printed_name
from facade_dspy.contracts.published_schema import ArticleDB, AssemblyDB
from facade_dspy.output.article_table import UNRESOLVED_OFFSET

FIELDS = ('depth', 'constraint', 'material', 'finish', 'color')
PLACED = ('edge_spacing', 'spacing')
BOUND = {'minimum': 'min ', 'min': 'min ', 'maximum': 'max ', 'max': 'max ', 'approx': 'approx '}


def _number(value):
    """A number of the deliverable: always positive (#179); signed values are used only inside a calculation."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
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


def _limit(low, high):
    part = [x if x is None or isinstance(x, str) else _number(x) + ' mm' for x in (low, high)]
    if part[0] is None or part[1] is None:
        return part[0] and 'min ' + part[0] or part[1] and 'max ' + part[1]
    if part[0] == part[1]:
        return part[0]
    both_mm = all(isinstance(x, (int, float)) for x in (low, high))
    return f'{_number(low)}-{_number(high)} mm' if both_mm else f'min {part[0]}, max {part[1]}'


def _edge(row):
    """End-to-centre (E/C) per rail end, the printed offset added (#117, #179)."""
    numbers, rules = row.get('edge_spacing') or {}, row.get('edge_spacing_rule') or {}
    approx = row.get('edge_spacing_bound') or {}
    ends = {}
    for end in ('x0', 'x1'):
        low, high = numbers.get(end) or (None, None)
        # A limit whose offset is not printed has no E/C (#179): null here, a question in questions.json.
        rule_low, rule_high = (
            None if r is None or UNRESOLVED_OFFSET in r else r for r in rules.get(end) or (None, None)
        )
        text = _limit(low if low is not None else rule_low, high if high is not None else rule_high)
        ends[end] = text and ('approx ' if end in approx else '') + text
    if ends['x0'] == ends['x1']:
        return ends['x0']
    return '; '.join(f'{end}: {text}' for end, text in ends.items() if text)


def _placement(row, details=None):
    spacing = row.get('spacing_rule')
    if row.get('spacing') is not None:
        spacing = BOUND.get(row.get('spacing_bound'), '') + _number(row['spacing']) + ' mm'
    quantity = row.get('quantity_rule')
    if row.get('quantity') is not None:
        per = f" per {row['quantity_per']}" if row.get('quantity_per') else ''
        quantity = BOUND.get(row.get('quantity_bound'), '') + _number(row['quantity']) + per
    values = dict(
        edge_spacing=_edge(row),
        spacing=spacing,
        spacing_span=row.get('spacing_span_rule'),
        quantity=quantity,
    )
    if not any(values.values()):
        return None
    page, detail, size = (details or {}).get(row.get('detail_id') or object(), (None, None, None))
    return dict(
        page=page, detail=detail, rail=row.get('rail'), condition=row.get('condition'), constraint=size, **values
    )


def _empty(**values):
    fields = (
        'page',
        'detail',
        'rail',
        'condition',
        'constraint',
        'edge_spacing',
        'spacing',
        'spacing_span',
        'quantity',
    )
    return {f: values.get(f) for f in fields}


def _same(left, right):
    return ' '.join((left or '').casefold().split()) == ' '.join((right or '').casefold().split())


def _name(article):
    """The printed description, else the name the reader gave apart from the number, else the printed label
    without its number ('For 32466 (50mm Transom)' is named 'Transom', not 'For'); a bare size is not a name."""
    named = None if (article.get('role_clarification') or '').startswith('role not printed') else article
    name = (
        _text((article.get('other') or {}).get('description'))
        or _printed_role((named or {}).get('profile_role'))
        or printed_name(article)
    )
    name = ' '.join(str(name or '').split())
    return name if re.search(r'[^\W\d_]{3}', name) else None


def _printed_role(role):
    """The role as the catalogue prints it ('Cover cap'); none when nothing printed names the part."""
    return None if role in ('other', 'fixation_point') else role


def _article(article, rows):
    # Each detail prints its own size (engineering decision): when the sizes differ between details, each
    # placement carries its detail's size, and a detail with a size but no other value is a placement too.
    occurrences = article.get('occurrences') or []
    differ = len({repr(o['size']) for o in occurrences if o.get('size')}) > 1
    details = {
        o.get('detail_id'): (o.get('page'), o.get('detail_title'), _text(o.get('size')) if differ else None)
        for o in occurrences
        if o.get('detail_id')
    }
    placements = [p for p in (_placement(row, details) for row in rows) if p]
    placed = {(p['page'], p['detail']) for p in placements}
    for page, title, size in dict.fromkeys(details.values()):
        if size and (page, title) not in placed:
            placements.append(_empty(page=page, detail=title, constraint=size))
    # A value no placement carries - printed with no rail, or with a rail scope no rail row takes ('each side')
    # - is a placement of its own under its printed condition, beside the others.
    shown = {p[f] for p in placements for f in ('edge_spacing', 'spacing', 'quantity')}
    extra = {}
    printed_facts = [
        (f, fact)
        for f in ('edge_spacing', 'spacing', 'quantity')
        for fact in [article.get(f), *article.get('places', {}).get(f, [])]
    ]
    for f, fact in printed_facts:
        fact = fact or {}
        condition = fact.get('condition')
        if f == 'quantity' and fact.get('per') and fact.get('value') is not None:  # '2 per half-trans.', as printed
            fact = dict(fact, value=f"{_number(fact['value'])} per {fact['per']}", unit=None)
        text = _text(dict(fact, condition=None))
        if not text or text in shown:  # already carried by a placement
            continue
        if condition and any(p[f] and _same(p['condition'], condition) for p in placements):
            continue
        extra.setdefault(condition, {}).setdefault(f, text)
    for condition, values in extra.items():
        rail = None if rows else (article.get('edge_spacing') or {}).get('rail')
        placements.append(_empty(rail=rail, condition=condition, **values))
    placements.sort(key=lambda p: (p['page'] is None, p['page'] or 0))  # by page; otherwise as built
    fields = {field: _text(article.get(field)) for field in FIELDS}
    other, seen = {}, set(fields.values())
    for key, value in (article.get('other') or {}).items():
        text = _text(value)
        # One printed value read under two names ('mass_per_length', 'weight_per_length') is kept once; a
        # bare number or a mark ('36', '●') can be different columns' values, so it is never merged.
        if (
            text
            and not (text in seen and re.search(r'[^\W\d_]', text))
            and key not in ('description', 'model_role')
            and not (placements and key.startswith(PLACED))
        ):
            other[key] = text
            seen.add(text)
    return dict(
        profile_id=article.get('profile_id'),  # as printed; 'A100*' is a different profile than 'A100'
        name=_name(article) if article.get('label') else _printed_role(article.get('profile_role')),
        **fields,
        placements=placements,
        other=other,  # per-rail values are in placements; model_role is an internal family
        pages=sorted({o['page'] for o in article.get('occurrences') or []} | {p for r in rows for p in r['pages']}),
    )


def _assembly(item, ids):
    relation = item['relation'] + (': ' + item['relation_clarification'] if item['relation'] == 'other' else '')
    fastener = item.get('fastener_assigned') or {}
    note = [*item.get('conditions', []), *item.get('sequence', []), item.get('position'), item.get('orientation')]
    return dict(
        relation=relation,
        participants=[
            dict(profile_id=p['article'], name=None, role=p['role'])
            if p['article'] in ids
            else dict(profile_id=None, name=p['article'], role=p['role'])
            for p in item['participants']
        ],
        fastener=(fastener.get('article_id') or fastener.get('type')) if item['relation'] == 'fixed' else None,
        system=item.get('system_part'),
        page=item['page'],
        note='; '.join(n for n in note if n) or None,
    )


def _numbered(assemblies, ids):
    """The data is keyed by profile_id (decided with the technical engineer): a relation with a part that
    prints no article ID is not published, like that part."""
    return [item for item in assemblies if all(p['article'] in ids for p in item['participants'])]


def _review(article_db, assembly_db):
    """questions.json entries for what the deliverables leave out: conflicts, missing fields and evidence."""
    items = []
    ids = {a['profile_id'] for a in article_db['articles'] if a.get('profile_id')}
    for article in (a for a in article_db['articles'] if a.get('profile_id')):  # the published articles
        name = article['profile_id']
        page = min((o['page'] for o in article.get('occurrences') or []), default=None)
        where = dict(pdf_page=page)
        items += [dict(category='conflict', message=f'{name}: {c}', provenance=where) for c in article['conflicts']]
        if article.get('missing_information'):
            message = f"{name}: not printed: {', '.join(article['missing_information'])}"
            items.append(dict(category='missing_information', message=message, provenance=where))
        evidence = [ref for value in article.values() if isinstance(value, dict) for ref in value.get('evidence') or []]
        evidence += [ref for value in article.get('other', {}).values() for ref in value.get('evidence') or []]
        if evidence:
            items.append(dict(category='evidence', message=str(name), evidence=evidence, provenance=where))
    for item in _numbered(assembly_db['assemblies'], ids):
        names = ' / '.join(p['article'] for p in item['participants'])
        message = f"{item['relation']}: {names}" + (
            f" ({item['inference_reason']})" if item.get('inference_reason') else ''
        )
        items.append(
            dict(
                category='evidence', message=message, evidence=item['evidence'], provenance=dict(pdf_page=item['page'])
            )
        )
        if item.get('missing_information'):
            message = f"{names}: not printed: {', '.join(item['missing_information'])}"
            items.append(dict(category='missing_information', message=message, provenance=dict(pdf_page=item['page'])))
    unique = {json.dumps(item, sort_keys=True): item for item in items}
    return list(unique.values())


def publish(article_db, assembly_db, table):
    """(article_db, assembly_db, review items) in the published form, validated against its schema."""
    rows = {}
    for row in table['articles']:
        rows.setdefault(row['profile_id'] or row['profile_role'], []).append(row)
    numbered = [a for a in article_db['articles'] if a.get('profile_id')]
    ids = {a['profile_id'] for a in numbered}
    # A part with no printed article ID is not published, nor any of its values (decided with the technical
    # engineer: every value is keyed by profile_id).
    articles = [_article(a, rows.pop(a['profile_id'], [])) for a in numbered]
    assemblies = [_assembly(item, ids) for item in _numbered(assembly_db['assemblies'], ids)]
    # The same printed assembly read twice on one page (two views of one joint) is published once.
    assemblies = list({json.dumps(item, sort_keys=True): item for item in assemblies}.values())
    published = (
        ArticleDB(catalogue=article_db['catalogue'], articles=articles).model_dump(),
        AssemblyDB(catalogue=assembly_db['catalogue'], assemblies=assemblies).model_dump(),
    )
    return (*published, _review(article_db, assembly_db))
