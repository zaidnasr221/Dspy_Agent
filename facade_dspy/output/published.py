"""The two published deliverables, projected from the internal article database, assembly database and
article table. Conflicts, missing fields and evidence go to questions.json, not into the deliverables."""

from copy import deepcopy
import json
import re

from facade_dspy.catalogue.articles import field_name
from facade_dspy.catalogue.conflicts import conflict_text
from facade_dspy.catalogue.lengths import LENGTH_FIELDS
from facade_dspy.knowledge.numbers import length_units, parse_length
from facade_dspy.contracts.published_schema import Article, ArticleDB, AssemblyDB, Placement
from facade_dspy.output.article_table import UNRESOLVED_OFFSET, question

FIELDS = ('depth', 'constraint', 'material', 'finish', 'color')
SIZES = ('depth', 'constraint')
PLACED = ('edge_spacing', 'spacing')
BOUND = {'minimum': 'min ', 'min': 'min ', 'maximum': 'max ', 'max': 'max ', 'approx': 'approx '}
RANGE = re.compile(r'(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?')
AS_PRINTED = ('profile_id', 'fastener', 'catalogue', 'system')
SECTION = re.compile(r'(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?')
ZERO = re.compile(r'(?<![\w.])0(?:\.0+)?(?![\w.])')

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

def _in_mm(key, fact, unit):
    """A length in mm: a printed length unit is converted; a number printed without a unit takes the
    catalogue's unit when its field is a length. Other units (g/m, cm4, degrees), counts and codes stay as printed."""
    if not fact or fact.get('value') is None:
        return fact
    printed = (fact.get('unit') or '').strip().lower()
    if printed and printed not in length_units() or not printed and field_name(key) not in LENGTH_FIELDS:
        return fact
    values = fact['value'] if isinstance(fact['value'], list) else [fact['value']]
    parsed = [parse_length(_number(v), printed or unit) for v in values]
    if any(p is None for p in parsed):
        return fact
    mm = [round(p[0], 3) for p in parsed]
    return dict(fact, value=mm if isinstance(fact['value'], list) else mm[0], unit='mm')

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
    return _range(*{'min': (value, None), 'max': (None, value)}.get(BOUND.get(bound, '').strip(), (value,) * 2)), per

def _placement(row, details=None):
    spacing = row.get('spacing_rule')
    if row.get('spacing') is not None:
        spacing = _value(dict(value=row['spacing'], unit='mm', bound=row.get('spacing_bound')))
    quantity, basis = row.get('quantity_rule'), None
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

def _spacing_text(value):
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

def _summary(placements):
    """edge_spacing, spacing, quantity and quantity_basis of the article: the one value of its placements, or
    their different values (spacing as text 'a | b'); null when none is printed."""

    def distinct(*fields):
        found = {}
        for p in placements:
            value = tuple(p[f] for f in fields)
            if value[0] is not None:
                found.setdefault(json.dumps(value), value)
        return list(found.values())

    edges = [v[0] for v in distinct('edge_spacing')]
    spacings = [v[0] for v in distinct('spacing')]
    counts = distinct('quantity', 'quantity_basis')
    return dict(
        edge_spacing=None if not edges else edges[0] if len(edges) == 1 else edges,
        spacing=None
        if not spacings
        else spacings[0]
        if len(spacings) == 1
        else ' | '.join(map(_spacing_text, spacings)),
        quantity=None if not counts else counts[0][0] if len(counts) == 1 else [c[0] for c in counts],
        quantity_basis=None if not counts else counts[0][1] if len(counts) == 1 else [c[1] for c in counts],
    )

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

def _article(article, rows, unit='mm'):
    # The size is the article's constraint only, chosen in source order (table first, engineer); placements
    # carry where a value is placed (page, detail, rail, condition), not a size.
    occurrences = article.get('occurrences') or []
    details = {o.get('detail_id'): (o.get('page'), o.get('detail_title')) for o in occurrences if o.get('detail_id')}
    placements = [p for p in (_placement(row, details) for row in rows) if p]
    # A value no placement carries - printed with no rail, or with a rail scope no rail row takes ('each side')
    # - is a placement of its own under its printed condition, beside the others.
    shown = {json.dumps(p[f]) for p in placements for f in ('edge_spacing', 'spacing', 'quantity')}
    extra = {}
    printed_facts = [
        (f, fact)
        for f in ('edge_spacing', 'spacing', 'quantity')
        for fact in [article.get(f), *article.get('places', {}).get(f, [])]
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
    for condition, values in extra.items():
        rail = None if rows else (article.get('edge_spacing') or {}).get('rail')
        placements.append(_empty(rail=rail, condition=condition, **values))
    placements.sort(key=lambda p: (p['page'] is None, p['page'] or 0))  # by page; otherwise as built
    fields = {field: _value(article.get(field)) if field in SIZES else _text(article.get(field)) for field in FIELDS}
    other, seen = {}, {_text(article.get(field)) for field in FIELDS}
    for key, value in (article.get('other') or {}).items():
        text = _text(_in_mm(key, value, unit))
        # One printed value read under two names ('mass_per_length', 'weight_per_length') is kept once; a
        # bare number or a mark ('36', '●') can be different columns' values, so it is never merged.
        if (
            text
            and not (text in seen and re.search(r'[^\W\d_]', text))
            and key not in ('description', 'model_role')
            and not (placements and key.startswith(PLACED))
        ):
            other[key] = _section(text, unit) or text  # '20 x 16 mm' is {"width": 20, "height": 16}
            seen.add(text)
    # What a count is per ('side', 'transom') is not a main field (engineer): when printed it is in other.
    summary = _summary(placements)
    basis = summary.pop('quantity_basis')
    bases = [b for b in (basis if isinstance(basis, list) else [basis]) if b is not None]
    if bases:
        other['quantity_basis'] = ' | '.join(dict.fromkeys(bases))
    for placement in placements:
        del placement['quantity_basis']
    # The values that matter come first, every one present (null when not printed); the rail and condition of
    # each value stay in placements below, for tools that draw conclusions from them.
    return dict(
        profile_id=article.get('profile_id'),  # as printed; 'A100*' is a different profile than 'A100'
        printed_role=article.get('printed_role'),  # as a table, then a profile sheet, prints it
        profile_role=None,  # the class, set by the classification service
        depth=fields['depth'],
        constraint=fields['constraint'],
        **summary,
        material=fields['material'],
        finish=fields['finish'],
        color=fields['color'],
        placements=placements,
        other=other,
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
            else dict(profile_id=None, name=p.get('name') or p['article'], role=p['role'])
            for p in item['participants']
        ],
        fastener=(fastener.get('article_id') or fastener.get('type')) if item['relation'] == 'fixed' else None,
        system=item.get('system_part'),
        page=item['page'],
        note='; '.join(n for n in note if n) or None,
    )

def _numbered(assemblies, ids):
    """The data is keyed by profile_id (decided with the technical engineer): a relation is published when at
    least one of its parts prints an article ID; a part without one appears by its printed name or kind."""
    return [item for item in assemblies if any(p['article'] in ids for p in item['participants'])]

def _review(article_db, assembly_db):
    """questions.json entries for what the deliverables leave out: conflicts, missing fields and evidence."""
    items = []
    ids = {a['profile_id'] for a in article_db['articles'] if a.get('profile_id')}
    for article in (a for a in article_db['articles'] if a.get('profile_id')):  # the published articles
        name = article['profile_id']
        page = min((o['page'] for o in article.get('occurrences') or []), default=None)
        where = dict(pdf_page=page)
        items += [question('conflict', f'{name}: {conflict_text(c)}', where) for c in article['conflicts']]
        if article.get('missing_information'):
            message = f"{name}: not printed: {', '.join(article['missing_information'])}"
            items.append(question('missing_information', message, where))
        evidence = [ref for value in article.values() if isinstance(value, dict) for ref in value.get('evidence') or []]
        evidence += [ref for value in article.get('other', {}).values() for ref in value.get('evidence') or []]
        if evidence:
            items.append(question('evidence', str(name), where, evidence=evidence))
    for item in _numbered(assembly_db['assemblies'], ids):
        names = ' / '.join(p['article'] for p in item['participants'])
        message = f"{item['relation']}: {names}" + (
            f" ({item['inference_reason']})" if item.get('inference_reason') else ''
        )
        items.append(question('evidence', message, dict(pdf_page=item['page']), evidence=item['evidence']))
        if item.get('missing_information'):
            message = f"{names}: not printed: {', '.join(item['missing_information'])}"
            items.append(question('missing_information', message, dict(pdf_page=item['page'])))
    unique = {json.dumps(item, sort_keys=True): item for item in items}
    return list(unique.values())

def _section(text, unit='mm'):
    """A section size printed width x height ('20 x 16', '20x16 mm') as {"width": .., "height": ..} in mm."""
    found = SECTION.fullmatch(text.strip())
    if not found:
        return None
    sizes = [parse_length(v, found[3] or unit) for v in found.group(1, 2)]
    return None if None in sizes else dict(width=_mm(sizes[0][0]), height=_mm(sizes[1][0]))

def lowercase(value, key=None):
    """Every text of a deliverable in lowercase, so the same word is never two values. An article ID stays
    exactly as printed (profile_id, and a fastener that can be one), as do the catalogue name and the system code
    (SG / CC)."""
    if isinstance(value, dict):
        return {k: lowercase(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [lowercase(v, key) for v in value]
    return value.lower() if isinstance(value, str) and key not in AS_PRINTED else value

def _zero(value):
    if isinstance(value, dict):
        return any(_zero(v) for v in value.values())
    if isinstance(value, list):
        return any(_zero(v) for v in value)
    return value == 0 if isinstance(value, (int, float)) else bool(value and ZERO.search(value))

def _zeros(articles):
    """A calculated value of 0 is kept and asked about, once: the depth, an E/C after its offset, a value in mm."""
    asked = set()
    for article in articles:
        where = dict(pdf_page=min(article['pages'], default=None))
        values = [('depth', article['depth'])]
        values += [('edge_spacing', p['edge_spacing']) for p in article['placements']]
        values += [
            (key, text) for key, text in article['other'].items() if isinstance(text, str) and text.endswith(' mm')
        ]
        for field, value in values:
            message = f"{article['profile_id']}: {field} is 0 ({json.dumps(value)})"
            if value is not None and _zero(value) and message not in asked:
                asked.add(message)
                yield question('zero_value', message, where, field=field)

def _closes(question, answer):
    """The question asks about exactly the answered field of the answered article ('depth' is not 'depth_rule')."""
    pid, field = answer['profile_id'], answer['field']
    message = question['message']
    return message.startswith(f'{pid}: {field}:') or (question.get('field') == field and message.startswith(f'{pid}:'))

ARTICLE_FIELDS = set(Article.model_fields) - {'profile_id', 'placements', 'other', 'pages'}
PLACEMENT_FIELDS = set(Placement.model_fields) - {'page', 'rail'}

def _answer(article, answer):
    """Apply one answer to its article; the reason it cannot be applied, or None."""
    if not isinstance(answer, dict) or not {'profile_id', 'field', 'value'} <= set(answer):
        return 'an answer needs profile_id, field and value'
    field, value = answer['field'], answer['value']
    if article is None:
        return f"no published article {answer['profile_id']}"
    if answer.get('page') is not None or answer.get('rail') is not None:
        if field not in PLACEMENT_FIELDS:
            return f'{field} is not a placement field'
        where = [
            p
            for p in article['placements']
            if all(p[k] == answer[k] for k in ('page', 'rail') if answer.get(k) is not None)
        ]
        if not where:
            return 'no placement on that page / rail'
        for placement in where:
            placement[field] = value
    elif field in ARTICLE_FIELDS:
        article[field] = value
    elif field in article['other']:
        article['other'][field] = value if isinstance(value, str) else json.dumps(value)
    else:
        return f'{field} is not a field of the article'
    Article.model_validate(article)  # a value of the wrong shape is refused here
    return None

def apply_answers(published, questions, answers):
    """The reviewer's answers (answers.json: profile_id, field, value, and page/rail for one placement) fill
    their fields, and the questions they answer are closed (engineer). An answer that cannot be applied (a
    missing key, an unknown article or field, a value of the wrong shape) changes nothing and is itself a
    question; the other answers are applied."""
    articles = {a['profile_id']: a for a in published['articles']}
    if not isinstance(answers, list):
        return published, [*questions, question('invalid_answer', 'answers.json: must be a list of answers', {})]
    for answer in answers:
        pid = answer.get('profile_id') if isinstance(answer, dict) else None
        kept = deepcopy(articles.get(pid))
        try:
            reason = _answer(articles.get(pid), answer)
        except (ValueError, TypeError, KeyError) as error:  # pydantic's ValidationError is a ValueError
            reason = str(error).splitlines()[0]
        if reason:
            if kept is not None:
                articles[pid].clear()
                articles[pid].update(kept)
            questions = [*questions, question('invalid_answer', f'answers.json: {json.dumps(answer)}: {reason}', {})]
            continue
        questions = [q for q in questions if not _closes(q, answer)]
        prefix = f'{pid}: not printed: '
        for q in questions:  # an answered field leaves the list of fields not printed
            if q['category'] == 'missing_information' and q['message'].startswith(prefix):
                left = [f for f in q['message'][len(prefix) :].split(', ') if f != answer['field']]
                q['message'] = prefix + ', '.join(left)
        questions = [q for q in questions if q['message'] != prefix]
    return ArticleDB.model_validate(published).model_dump(), questions

def references(article_db):
    """Every place each published profile_id was read (page, detail or table, view, printed label), by page."""
    found = {}
    for article in (a for a in article_db['articles'] if a.get('profile_id')):
        places = found.setdefault(article['profile_id'], [])
        for o in article.get('occurrences') or []:
            place = dict(page=o['page'], detail=o.get('detail_title'), view=o.get('view_type'), label=o.get('label'))
            if place not in places:
                places.append(place)
    return [dict(profile_id=k, references=sorted(v, key=lambda p: p['page'] or 0)) for k, v in found.items()]

def publish(article_db, assembly_db, table, unit='mm'):
    """(article_db, assembly_db, review items) in the published form, validated against its schema."""
    rows = {}
    for row in table['articles']:
        rows.setdefault(row['profile_id'] or row['profile_role'], []).append(row)
    numbered = [a for a in article_db['articles'] if a.get('profile_id')]
    ids = {a['profile_id'] for a in numbered}
    # A part with no printed article ID is not published, nor any of its values (decided with the technical
    # engineer: every value is keyed by profile_id).
    articles = [_article(a, rows.pop(a['profile_id'], []), unit) for a in numbered]
    assemblies = [_assembly(item, ids) for item in _numbered(assembly_db['assemblies'], ids)]
    # The same printed assembly read twice on one page (two views of one joint) is published once.
    assemblies = list({json.dumps(item, sort_keys=True): item for item in assemblies}.values())
    published = (
        ArticleDB(catalogue=article_db['catalogue'], articles=articles).model_dump(),
        AssemblyDB(catalogue=assembly_db['catalogue'], assemblies=assemblies).model_dump(),
    )
    return (*published, _review(article_db, assembly_db) + list(_zeros(published[0]['articles'])))
