"""The two published deliverables, projected from the internal article database, assembly database and
article table. Conflicts, missing fields and evidence go to questions.json, not into the deliverables."""

from copy import deepcopy
import json
import re
from collections import Counter, defaultdict

from cwc_catalogue.postprocess.conflicts import conflict_text
from cwc_catalogue.contracts.published_schema import Article, ArticleDB, RelationDB
from cwc_catalogue.output.questions import asked_fields, close, not_printed, question
from cwc_catalogue.output.units import in_mm, section_size
from cwc_catalogue.output.placement_values import (
    _range,
    _text,
    _value,
    count_text as _count_text,
    spacing_text as _spacing_text,
)
from cwc_catalogue.knowledge.fields import FINISH_FIELDS, PLACEMENT_FIELDS
from cwc_catalogue.postprocess.angles import ANGLE_PROPERTIES
from cwc_catalogue.postprocess.lengths import pair_key
from cwc_catalogue.postprocess.scope import applicability_marks, not_article_values
from cwc_catalogue.postprocess.deliverables import infill_name
from cwc_catalogue.knowledge.numbers import length_units, parse_length

FIELDS = ('depth', 'constraint', *FINISH_FIELDS)  # the published article's own values; constraint is published only
SIZES = ('depth', 'constraint')
PLACED = tuple(f for f in PLACEMENT_FIELDS if f != 'quantity')  # other keys named after them ('spacing_rule')
AS_PRINTED = ('profile_id', 'fastener', 'catalogue', 'system', 'detail_id', 'alternative', 'designation')
NO_DETAIL = dict(page=None, detail=None)
ZERO = re.compile(r'(?<![\w.])0(?:\.0+)?(?![\w.])')

def _join(texts):
    """Different printed texts joined 'a | b', each once whatever its letter case (the deliverables are lowercase)."""
    kept = {}
    for text in (part for text in map(str, texts) for part in text.split(' | ')):
        kept.setdefault(' '.join(text.casefold().split()), text)
    return ' | '.join(kept.values())

def _summary(placements):
    """edge_spacing, spacing, quantity and quantity_basis of the article: the one value of its placements, or
    their different values (spacing and quantity as text 'a | b'); null when none is printed."""

    def distinct(*fields):
        found = {}
        for p in placements:
            value = tuple(p.get(f) for f in fields)
            if value[0] is not None:  # 'Max d' and 'max d' are one value: the deliverables are lowercase
                found.setdefault(json.dumps(value).casefold(), value)
        return list(found.values())

    edges = [v[0] for v in distinct('edge_spacing')]
    spacings = [v[0] for v in distinct('spacing')]
    counts = distinct('quantity', 'quantity_basis')
    return dict(
        edge_spacing=None if not edges else edges[0] if len(edges) == 1 else edges,
        spacing=None if not spacings else spacings[0] if len(spacings) == 1 else _join(map(_spacing_text, spacings)),
        # different counts as text 'a | b', each with what it is per ('2 per side | 4 per transom'), so a list
        # stays one count's [min, max]
        quantity=None
        if not counts
        else counts[0][0]
        if len(counts) == 1
        else _join(_count_text(count) + (f' per {basis}' if basis else '') for count, basis in counts),
        quantity_basis=counts[0][1] if len(counts) == 1 else None,
    )

def _angle(fact):
    """An angle in degrees as found: a number, [min, max] with a missing limit null, or text as printed (the angles
    of one page 'a | b', an approximate angle)."""
    if not fact or fact.get('value') is None:
        return None
    value, bound = fact['value'], fact.get('bound')
    if isinstance(value, str) or bound == 'approx' or fact.get('condition'):
        return _text(fact)
    if isinstance(value, list):
        return [_degrees(v) for v in value]
    return {'minimum': [_degrees(value), None], 'maximum': [None, _degrees(value)]}.get(bound, _degrees(value))

def _size(fact):
    """A size as found (_value); a width and a height the page names as {"width": .., "height": ..}, each a number
    or [min, max] in mm. Two sizes whose order is unknown stay text as printed ('12 x 8 mm')."""
    pair = pair_key(fact['value']) if fact and isinstance(fact.get('value'), str) else None
    if pair is None or not pair.ordered:
        return _value(fact)
    return dict(width=_range(pair.width[0], pair.width[-1]), height=_range(pair.height[0], pair.height[-1]))

def _infill_values(facts, unit):
    """The infill values as printed, each once: a plain number in mm, a printed range [min, max] (one infill
    range, never two infills), anything else ('9 (44.2)', '6mm glass or composite sh.') as text."""
    found = {}
    for fact in facts:
        value = fact.get('value')
        if isinstance(value, list):  # a range read as [min, max]: one value, a missing limit null
            ends = [None if v is None else _degrees(round(abs(float(v)), 3)) for v in value]
            found.setdefault(json.dumps(ends), ends)
            continue
        for part in str(value).split(' | '):
            text = ' '.join(str(part).split())
            # the column's unit joined to a text cell ('9 (44.2) mm') is not printed in it: a text not ending in a number
            last = text.rsplit(' ', 1)
            if len(last) == 2 and last[1].casefold() in length_units() and not re.search(r'\d$', last[0]):
                text = last[0]
            if not text or text.casefold() == 'none':
                continue
            parsed = parse_length(text, fact.get('unit') or unit)
            if parsed and parsed[1] is None:  # one number, however printed ('6', '6 mm', '6.0'): once
                number = _degrees(round(parsed[0], 3))
                found.setdefault(json.dumps(number), number)
            else:
                found.setdefault(text.casefold(), text)
    return list(found.values()) or None

def _degrees(value):
    return int(value) if float(value).is_integer() else round(value, 3)

def _line(fact):
    """A value as printed (_text), on one line: a table cell's line breaks are spaces (review 2026-12-16)."""
    text = _text(fact)
    return ' '.join(text.split()) if isinstance(text, str) else text

def _marks(other):
    """[(column, is a symbol)] of the values of other that are a printed mark (field_names.json applicability_marks);
    a true/false value is never a mark."""
    marks = applicability_marks()
    found = []
    for key, value in other.items():
        raw = value.get('value') if isinstance(value, dict) else value
        text = _line(value)
        if isinstance(raw, str) and isinstance(text, str) and text.casefold() in marks:
            found.append((key, not any(ch.isalnum() for ch in text)))
    return found

def matrix_columns(articles):
    """The columns of a compatibility matrix: those two or more articles are marked in."""
    counts = Counter(key for article in articles for key, _ in _marks(article.get('other') or {}))
    return {key for key, count in counts.items() if count >= 2}

def _marked_columns(other, matrix=frozenset()):
    """The columns of a compatibility matrix the article is marked in. A mark that is also a word or a letter ('x',
    'yes') counts in a column other articles are marked in too, or beside another marked column of its own; a property
    'X' read alone stays a value. A symbol ('●') always counts."""
    found = _marks(other)
    if len(found) >= 2:
        return [key for key, _ in found]
    return [key for key, symbol in found if symbol or key in matrix]

def _article(article, rows, unit='mm', matrix=frozenset()):
    # The size is the article's constraint only, chosen in source order (table first, engineer); placements
    # carry where a value is placed (page, detail, rail, condition), not a size.
    occurrences = article.get('occurrences') or []
    details = {
        o['detail_id']: dict(page=o.get('page'), detail=o.get('detail_title'))
        for o in occurrences
        if o.get('detail_id')
    }
    # Every value is a row of the article table (a value printed with no rail, or with a rail scope no rail row
    # takes, is a row of its own there): each row is one placement.
    placements = [
        dict(row['placement'], **details.get(row.get('detail_id'), NO_DETAIL)) for row in rows if row['placement']
    ]
    placements.sort(key=lambda p: (p['page'] is None, p['page'] or 0))  # by page; otherwise as built
    fields = {field: _size(article.get(field)) if field in SIZES else _line(article.get(field)) for field in FIELDS}
    other, seen = {}, {_line(article.get(field)) for field in FIELDS}
    # the marked columns of a compatibility matrix are the article's applicability (ADR 3.6), not values of their own
    marked = _marked_columns(article.get('other') or {}, matrix)
    for key, value in (article.get('other') or {}).items():
        if key in marked:
            continue
        text = _line(in_mm(key, value, unit))
        # One printed value read under two names ('mass_per_length', 'weight_per_length') is kept once; a
        # bare number or a mark ('36', '●') can be different columns' values, so it is never merged.
        if (
            text
            and not (text in seen and re.search(r'[^\W\d_]', text))
            and key not in ('description', 'model_role')
            and key not in not_article_values()  # the catalogue page a table points to: not the article's
            and not (key in ANGLE_PROPERTIES and article.get('constraint_angle'))  # published as constraint_angle
            and not (placements and key.startswith(PLACED))
            and not infill_name(key, value)  # published as infill_constraint
        ):
            other[key] = section_size(text, unit) or text  # '20 x 16 mm' is {"width": 20, "height": 16}
            seen.add(text)
    if marked and 'applicability' not in other:
        other['applicability'] = ' | '.join(k.replace('_', ' ') for k in marked)
    # A quantity rule printed in a detail ('as per grids') is not a count (engineer): it is other.quantity_rule.
    rules = [other.get('quantity_rule'), *(row.get('quantity_rule') for row in rows)]
    if any(rules):
        other['quantity_rule'] = _join(r for r in rules if r)
    # What a count is per ('side', 'transom') is not a main field (engineer): when printed it is in other.
    summary = _summary(placements)
    if basis := summary.pop('quantity_basis'):  # one count: what it is per; several: in the quantity text
        other['quantity_basis'] = basis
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
        # the infill (glass) the article is used with, as printed (engineer 2026-12-15)
        infill_constraint=_infill_values(
            [v for k, v in (article.get('other') or {}).items() if infill_name(k, v)], unit
        ),
        constraint_angle=_angle(article.get('constraint_angle')),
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
        note='; '.join(n for n in note if n) or None,
    )

def _detail_angle(angle, ids):
    return dict(
        value=_angle(angle),
        between=[
            dict(profile_id=p['article'], name=None)
            if p['article'] in ids
            else dict(profile_id=None, name=p.get('name') or p['article'])
            for p in angle['between']
        ]
        if angle.get('between')
        else None,
    )

def _details(relation_db, ids):
    """Each detail with a published relation or an angle, by page: its system, relations and angles. The same
    printed relation read twice on one page (two views of one joint) is published once, in its first detail."""
    relations, known = defaultdict(list), list(relation_db.get('details') or [])
    for item in relation_db['assemblies']:
        detail_id = item.get('detail_id') or f"p{item['page']}"
        relations[detail_id].append(_assembly(item, ids))
        if all(d['detail_id'] != detail_id for d in known):  # a relation's detail not listed: from it
            known.append(
                dict(
                    detail_id=detail_id,
                    page=item['page'],
                    detail_title=item.get('detail_title'),
                    view_type=item.get('view_type'),
                    position=None,
                    system=item.get('system_part'),
                    angles=[],
                )
            )
    details, seen = [], set()
    for detail in sorted(known, key=lambda d: d['page']):
        found = []
        for relation in relations[detail['detail_id']]:
            if (key := (detail['page'], json.dumps(relation, sort_keys=True))) not in seen:
                seen.add(key)
                found.append(relation)
        angles = [_detail_angle(a, ids) for a in detail['angles'] if a.get('value') is not None]  # a letter alone: none
        if found or angles:
            details.append(
                dict(
                    page=detail['page'],
                    detail_id=detail['detail_id'],
                    detail_title=detail.get('detail_title'),
                    view_type=detail.get('view_type'),
                    position=detail.get('position'),
                    system=detail.get('system'),
                    relations=found,
                    assembly_constraint_angle=angles,
                )
            )
    return details

def _fields(missing):
    """The fields not printed, without the pipeline's own notes ('fastener not identified', 'rail or unit
    unresolved'): those are not fields the reviewer can fill; they are asked about as they are (_notes)."""
    return [m for m in missing or [] if re.fullmatch(r'\w+', m)]

def _notes(missing):
    """What the pipeline could not settle, as its notes say; a variant not identified has its own question."""
    return [m for m in missing or [] if not re.fullmatch(r'\w+', m) and not m.startswith('variant not identified')]

def _review(article_db, relation_db):
    """questions.json entries for what the deliverables leave out: conflicts and missing fields."""
    items = []
    for article in (a for a in article_db['articles'] if a.get('profile_id')):  # the published articles
        name = article['profile_id']
        page = min((o['page'] for o in article.get('occurrences') or []), default=None)
        where = dict(pdf_page=page)
        items += [
            question('conflict', f'{name}: {conflict_text(c)}', where, about=(name, [c['field']]))
            for c in article['conflicts']
        ]
        if missing := _fields(article.get('missing_information')):
            items.append(not_printed(name, missing, where))
        if notes := _notes(article.get('missing_information')):
            items.append(question('unresolved', f"{name}: {'; '.join(notes)}", where))
    for item in relation_db['assemblies']:
        names = ' / '.join(p['article'] for p in item['participants'])
        if missing := _fields(item.get('missing_information')):
            message = f"{names}: not printed: {', '.join(missing)}"
            items.append(question('missing_information', message, dict(pdf_page=item['page'])))
        if notes := _notes(item.get('missing_information')):
            items.append(question('unresolved', f"{names}: {'; '.join(notes)}", dict(pdf_page=item['page'])))
    unique = {json.dumps(item, sort_keys=True): item for item in items}
    return list(unique.values())

def lowercase(value, key=None):
    """Every text of a deliverable in lowercase, so the same word is never two values. An article ID stays
    exactly as printed (profile_id, a fastener that can be one, and the article printed as an alternative), as do
    the catalogue name and the system code (SG / CC / semi-SG)."""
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
                yield question('zero_value', message, where, about=(article['profile_id'], [field]), field=field)

ARTICLE_FIELDS = set(Article.model_fields) - {'profile_id', 'placements', 'other', 'pages'}
ANSWERED_PLACES = ('edge_spacing', 'spacing', 'quantity')  # a placement's values; never its detail or condition

def _fold(value):
    """A rail is matched as the published deliverables print it: in lowercase."""
    return value.casefold() if isinstance(value, str) else value

def _bases(article):
    """What each placement's count is per, read back from the published article: other.quantity_basis for one
    count, the quantity text ('2 per side | 4 per transom') for several."""
    single = (article.get('other') or {}).get('quantity_basis')
    text = article['quantity'] if isinstance(article.get('quantity'), str) else ''
    per = defaultdict(set)
    for part in text.split(' | '):
        count, found, basis = part.partition(' per ')
        if found:
            per[count.strip()].add(basis.strip())
    # the same count printed per two bases ('2 per side | 2 per transom'): which one a placement has is unknown
    bases = [
        per.get(_count_text(p['quantity']), {single}) if p.get('quantity') is not None else {None}
        for p in article['placements']
    ]
    return [next(iter(b)) if len(b) == 1 else None for b in bases], any(len(b) > 1 for b in bases)

def _answer(article, answer, asked=(), notes=None):
    """Apply one answer to its article; the reason it cannot be applied, or None. An other value can be set when
    the article has it or a question asks for it (asked: the fields its questions are about), such as a value
    left out for a conflict; it is kept as given (text, or a width x height {"width", "height"}). A placement
    answer sets the article's value of that field again from its placements; the others stay as they are."""
    notes = [] if notes is None else notes  # what the answer leaves to ask
    if not isinstance(answer, dict) or not {'profile_id', 'field', 'value'} <= set(answer):
        return 'an answer needs profile_id, field and value'
    field, value = answer['field'], _positive(answer['value'])
    if article is None:
        return f"no published article {answer['profile_id']}"
    if answer.get('page') is not None or answer.get('rail') is not None:
        if field not in ANSWERED_PLACES:
            return f'{field} is not a placement field'
        where = [
            p
            for p in article['placements']
            if all(_fold(p[k]) == _fold(answer[k]) for k in ('page', 'rail') if answer.get(k) is not None)
        ]
        if not where:
            return 'no placement on that page / rail'
        bases, unclear = _bases(article)  # what each count is per, before the answer changes a count
        if field == 'quantity' and unclear:
            notes.append(f"{article['profile_id']}: quantity: what is each count per? {article['quantity']}")
        for placement in where:
            placement[field] = value
        if field in ('edge_spacing', 'spacing', 'quantity'):  # only the answered field follows its placements
            summary = _summary([dict(p, quantity_basis=b) for p, b in zip(article['placements'], bases)])
            article[field] = summary[field]
            if field == 'quantity':
                article['other'].pop('quantity_basis', None)
                if summary['quantity_basis']:
                    article['other']['quantity_basis'] = summary['quantity_basis']
    elif field in ARTICLE_FIELDS:
        article[field] = value
    elif value is None:
        return f'{field}: an other value needs a value'
    elif field in article['other'] or field in asked:
        article['other'][field] = value if isinstance(value, (str, dict)) else json.dumps(value)
    else:
        return f'{field} is not a field of the article'
    Article.model_validate(article)  # a value of the wrong shape is refused here
    return None

def _positive(value):
    """Every published number is positive (ADR 1.3), an answered one too."""
    if isinstance(value, bool) or not isinstance(value, (int, float, list)):
        return value
    return [_positive(v) for v in value] if isinstance(value, list) else abs(value)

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
        pid = pid if isinstance(pid, str) else None  # a profile_id that is no text names no article
        kept = deepcopy(articles.get(pid))
        try:
            notes = []  # what the answer leaves to ask
            reason = _answer(articles.get(pid), answer, asked_fields(questions, pid), notes)
        except (ValueError, TypeError, KeyError) as error:  # pydantic's ValidationError is a ValueError
            reason = str(error).splitlines()[0]
        if reason:
            if kept is not None:
                articles[pid].clear()
                articles[pid].update(kept)
            questions = [*questions, question('invalid_answer', f'answers.json: {json.dumps(answer)}: {reason}', {})]
            continue
        questions = close(questions, answer)
        questions += [question('conflict', text, {}) for text in notes]  # a later answer does not close it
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

def publish(article_db, relation_db, table, unit='mm'):
    """(article_db, relation_db, review items) in the published form, validated against its schema."""
    rows = {}
    for row in table['articles']:
        rows.setdefault(row['profile_id'] or row['profile_role'], []).append(row)
    numbered = [a for a in article_db['articles'] if a.get('profile_id')]
    ids = {a['profile_id'] for a in numbered}
    # A part with no printed article ID is not published, nor any of its values (decided with the technical
    # engineer: every value is keyed by profile_id).
    matrix = matrix_columns(numbered)
    articles = [_article(a, rows.pop(a['profile_id'], []), unit, matrix) for a in numbered]
    published = (
        ArticleDB(catalogue=article_db['catalogue'], articles=articles).model_dump(),
        RelationDB(catalogue=relation_db['catalogue'], details=_details(relation_db, ids)).model_dump(),
    )
    return (*published, _review(article_db, relation_db) + list(_zeros(published[0]['articles'])))
