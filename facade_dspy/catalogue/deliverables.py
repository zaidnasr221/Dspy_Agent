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
import json
import re
from facade_dspy.catalogue.articles import _field_name
from facade_dspy.catalogue.lengths import LENGTH_FIELDS, comparison_key
from facade_dspy.contracts.schema import validate_deliverables, ReviewView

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
        if role == 'other':
            role = article.get('role_clarification') or 'other'
        record = dict(profile_id=profile_id, profile_role=role, article_type=article['article_type'])
        for field in FIELDS:
            record[field] = _review_value(article.get(field))
        if article['article_type'] != 'piece':
            record['edge_spacing'] = record['spacing'] = None
        record['other'] = {
            key: _review_value(value) for key, value in article.get('other', {}).items()
            if key not in ('material', 'finish', 'color') and _review_value(value) is not None
        }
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


def _merge(rows):
    rows = sorted(rows, key=lambda pair: _rank(pair[0]))
    first, _ = rows[0]
    record = dict(profile_id=first['profile_id'], profile_role=first['profile_role'],
                  role_clarification=first.get('role_clarification'), article_type=first['article_type'],
                  label=first['label'], other={}, systems=[], occurrences=[], sources=[], conflicts=[],
                  missing_information=[], evidence_status=first['evidence_status'])
    roles = {r['profile_role'] for r, _ in rows if r['profile_role'] != 'other'}
    if len(roles) > 1:
        record['conflicts'].append('profile_role: ' + ', '.join(sorted(roles)))
    if record['profile_role'] == 'other' and roles:
        record['profile_role'], record['role_clarification'] = sorted(roles)[0], None
    types = {r['article_type'] for r, _ in rows if r['article_type']}
    if len(types) > 1:
        record['conflicts'].append('article_type: ' + ', '.join(sorted(types)))
    if record['article_type'] is None and types:
        record['article_type'] = sorted(types)[0]
    for field in FIELDS:
        chosen = None
        for row, output in rows:
            value = row.get(field)
            if not value:
                continue
            if chosen is None:
                chosen = deepcopy(value)
            elif not _same(chosen, value, field):
                record['conflicts'].append(f"{field}: {json.dumps({k:v for k,v in value.items() if k != 'evidence' and v is not None}, ensure_ascii=False)} on page {output['page']}")
            else:
                chosen.setdefault('evidence', []).extend(e for e in value.get('evidence', []) if e not in chosen['evidence'])
        record[field] = chosen
        if chosen is None:
            record['missing_information'].append(field)
    if record['article_type'] not in (None, 'piece'):
        record['missing_information'] = [m for m in record['missing_information'] if m not in ('edge_spacing', 'spacing')]
    for row, output in rows:
        record['conflicts'] += row.get('conflicts', [])
        for name, value in row.get('other', {}).items():
            name = _field_name(name)
            if name not in record['other']:
                record['other'][name] = deepcopy(value)
            elif not _same(record['other'][name], value, name):
                record['conflicts'].append(f"{name}: {json.dumps({k:v for k,v in value.items() if k != 'evidence' and v is not None}, ensure_ascii=False)} on page {output['page']}")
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
    record['conflicts'] = list(dict.fromkeys(record['conflicts']))
    return record


def _printed_depth(article, rows):
    if article['depth'] is not None or article['article_type'] not in ('bar', 'piece'):
        return
    sizes = {}
    for row, _ in rows:
        for name, fact in row.get('other', {}).items():
            if _field_name(name) != 'printed_size' or fact.get('unit') not in (None, '', 'mm'):
                continue
            evidence = [item for item in fact.get('evidence', []) if item['kind'] == 'table']
            if not evidence:
                continue
            match = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*', str(fact['value']), re.I)
            if not match:
                return
            value = float(match[1].replace(',', '.'))
            sources = sizes.setdefault(value, [])
            sources.extend(item for item in evidence if item not in sources)
    if len(sizes) == 1:
        value, evidence = next(iter(sizes.items()))
        article['depth'] = dict(value=value, unit='mm', evidence=evidence)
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
