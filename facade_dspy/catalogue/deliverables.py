"""Catalogue deliverables of the classification process.

ARTICLE DB : one record per article (profile_id) across the whole catalogue, with
             profile_id, profile_role, depth, edge_spacing, spacing, quantity, material, finish,
             color and all else found ('other'); every value keeps its evidence.
ASSEMBLY DB: every verified relation (clamped, bonded, fixed, supported, movement, insertion,
             other + clarification) with fastener_assigned for 'fixed' only.

Built only from validated per-detail outputs, so nothing here is new extraction: it is the
merge of what each detail proved. Disagreeing values are never averaged or chosen silently;
the first explicit value is kept and every other one is listed in 'conflicts' with its page.
"""
from copy import deepcopy
from facade_dspy.catalogue.articles import _field_name
from facade_dspy.catalogue.conflicts import conflict_text, consolidate_conflicts, is_ditto
from facade_dspy.catalogue.lengths import LENGTH_FIELDS, comparison_key, is_repeat_span
from facade_dspy.contracts.schema import validate_deliverables, ReviewView
from facade_dspy.knowledge.rules import classes
from facade_dspy.knowledge.numbers import length_units, parse_length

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
        if article['article_type'] != 'piece':
            record['edge_spacing'] = record['spacing'] = None
        record['other'] = {
            key: _review_value(value) for key, value in article.get('other', {}).items()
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
                if assembly['relation'] == 'fixed' and fastener and (fastener.get('article_id') or fastener.get('type')):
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
            fields['value'] = comparison_key(field, fields['value'], fields.pop('unit', None),
                                             fields.pop('bound', None))
        return fields

    return comparable(a) == comparable(b)


def _rank(row):
    return 0 if row['evidence_status'] == 'explicit' else 1


def nonnumeric_depth(fact):
    return (fact and fact.get('value') is not None and type(fact['value']) not in (int, float)
            and parse_length(fact['value'], fact.get('unit')) is None)


def _append_conflict(record, field, left, right, left_page, right_page):
    if text := conflict_text(left, right, left_page, right_page):
        record['conflicts'].append(f'{field}: {text}')


def _merge(rows):
    rows = sorted(rows, key=lambda pair: _rank(pair[0]))
    first, _ = rows[0]
    record = dict(profile_id=first['profile_id'], profile_role=first['profile_role'],
                  role_clarification=first.get('role_clarification'), article_type=first['article_type'],
                  label=first['label'], other={}, systems=[], occurrences=[], sources=[], conflicts=[],
                  missing_information=[], evidence_status=first['evidence_status'])
    roles = {r['profile_role']: out['page'] for r, out in reversed(rows) if r['profile_role'] != 'other'}
    types = {r['article_type']: out['page'] for r, out in reversed(rows) if r['article_type']}
    for field, claims in [('profile_role', roles), ('article_type', types)]:
        if claims:
            first_value, page = next(iter(claims.items()))
            for value, other_page in list(claims.items())[1:]:
                _append_conflict(record, field, {'value': first_value}, {'value': value}, page, other_page)
    if record['profile_role'] == 'other' and roles:
        record['profile_role'], record['role_clarification'] = sorted(roles)[0], None
    if record['article_type'] is None and types:
        record['article_type'] = sorted(types)[0]
    observed = [(field, {'value': row[field]}, output['page'])
                for row, output in rows for field, claims in [('profile_role', roles), ('article_type', types)]
                if row[field] in claims]
    for field in FIELDS:
        chosen = None
        chosen_page = None
        for row, output in rows:
            value = row.get(field)
            if (not value or is_ditto(value.get('value')) or (field == 'depth' and nonnumeric_depth(value))
                    or (field == 'spacing' and is_repeat_span(value.get('value')))):
                continue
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
                chosen.setdefault('evidence', []).extend(e for e in value.get('evidence', []) if e not in chosen['evidence'])
        record[field] = chosen
        if chosen is None:
            record['missing_information'].append(field)
    if record['article_type'] not in (None, 'piece'):
        record['missing_information'] = [m for m in record['missing_information'] if m not in ('edge_spacing', 'spacing')]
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
                kept.setdefault('evidence', []).extend(e for e in value.get('evidence', []) if e not in kept['evidence'])
        record['systems'] = sorted(set(record['systems']) | set(row.get('system') or []))
        record['occurrences'].append(dict(page=output['page'], detail_id=output['detail_id'],
                                          occurrence_id=row.get('occurrence_id'), label=row['label'],
                                          view_type=output.get('view_type')))
        record['sources'] += [s for s in row['sources'] if s not in record['sources']]
        record['missing_information'] += [m for m in row['missing_information']
                                          if m not in FIELDS and m not in record['missing_information']]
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
            if _field_name(name) != 'printed_size' or length_units().get(
                (fact.get('unit') or 'mm').lower()
            ) != 1:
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


def build(catalogue, outputs):
    """(article_db, assembly_db) for one catalogue, validated against the deliverable contract."""
    grouped, order = {}, []
    for output in outputs:
        for row in output['article_database']:
            key = _key(row, output)
            if key not in grouped:
                grouped[key] = []
                order.append(key)
            grouped[key].append((row, output))
    articles = [_merge(grouped[key]) for key in order]
    for article, key in zip(articles, order):
        _printed_depth(article, grouped[key])
        for field in FIELDS:
            extra, core = article['other'].get(field), article.get(field)
            if extra and core and extra['value'] == core['value']:
                del article['other'][field]
    labels = {a['label'] for a in articles}
    assemblies = []
    for output in outputs:
        for item in output['assembly_database']:
            assemblies.append(dict(item, catalogue=catalogue, detail_title=output.get('title')))
    # A participant without a printed ID is named by its label; keep it resolvable in the Article DB.
    missing = {p['article'] for a in assemblies for p in a['participants']} - labels - {a['profile_id'] for a in articles}
    if missing:
        raise ValueError(f'Assembly participants missing from the Article DB: {sorted(missing)}')
    return validate_deliverables(dict(catalogue=catalogue, articles=articles),
                                 dict(catalogue=catalogue, assemblies=assemblies))
