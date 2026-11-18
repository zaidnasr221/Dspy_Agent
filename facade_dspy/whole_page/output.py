"""Convert whole-page observations through the shared evidence-preserving DB contract."""

from copy import deepcopy
import re

from facade_dspy.catalogue import deliverables
from facade_dspy.catalogue.conflicts import conflict_text, is_ditto
from facade_dspy.knowledge import rules
from facade_dspy.knowledge.numbers import NUMBER, printed_number
from facade_dspy.catalogue.articles import _field_name
from facade_dspy.catalogue.catalogue_databases import _edge_distance
from facade_dspy.contracts.schema import validate_output
from facade_dspy.core.storage import dump
from facade_dspy.output.article_table import build_article_table, article_table_review_questions, article_table_summary


def _source(page, text):
    return dict(page=page, kind='detail', bbox=None, text=text)


def _printed_value(value, quote):
    if value is None or not quote.strip():
        return False
    values = value if isinstance(value, list) else [value]
    numbers = [float(printed_number(n)) for n in re.findall(r'(?<![\d.,])' + NUMBER, quote)]
    return all(
        any(float(v) == n for n in numbers)
        if isinstance(v, (int, float))
        else bool(re.search(r'(?<!\w)' + re.escape(rules.norm(str(v))) + r'(?!\w)', rules.norm(quote)))
        for v in values
    )


def detail_outputs(catalogue, result):
    """Keep separate occurrences; a missing ID is never a licence to merge parts."""
    page, obs = result['page'], result['observations']
    parts = {p['id']: p for p in obs['parts']}
    details = {d['id']: d for d in obs.get('details', [])}
    groups = {}
    for part in parts.values():
        groups.setdefault(part.get('detail_id') or 'page', []).append(part)
    outputs, questions = [], []

    def question(message, **context):
        questions.append(dict(page=page, message=message, **context))

    for message in [
        *obs.get('missing_information', []),
        *result.get('unresolved_local', []),
        *result.get('resolution', {}).get('unresolved', []),
    ]:
        question(message)
    for measurement in result.get('section_measurements', []):
        question('Section measurement has no article owner', measurement=measurement)
    measurements = obs['measurements'] + result.get('resolution', {}).get('measurements', [])
    for lookup in obs.get('lookups', []):
        for part in parts.values():
            if part.get('article_id') and rules.article_key(part['article_id']) == rules.article_key(
                lookup['article_id']
            ):
                if not any(m['occurrence'] == part['id'] and m['field'] == lookup['field'] for m in measurements):
                    question('Dependency unresolved: ' + lookup['question'], occurrence=part['id'])
    for key, members in groups.items():
        did = f'page:{page}:detail:{key}'
        drawing = details.get(key, {})
        rows, assemblies = [], []
        local = {p['id']: p for p in members}
        ref = lambda ident: parts[ident].get('article_id') or parts[ident]['label']
        occurrence = lambda ident: f'page:{page}:part:{ident}'
        for part in members:
            role = part.get('profile_role') or 'other'
            row = dict(
                profile_id=part.get('article_id'),
                label=part['label'],
                occurrence_id=occurrence(part['id']),
                profile_role=role,
                role_clarification=(part.get('role_clarification') or part['label']) if role == 'other' else None,
                article_type=part.get('article_type'),
                other={},
                conflicts=[],
                sources=[_source(page, part['location'])],
                evidence_status='visual',
                inference_reason=part['location'] or 'Whole-page component observation',
                missing_information=list(part.get('missing_information', [])),
            )
            for field in ('material', 'finish', 'color'):
                value, quote = part.get(field), part.get('printed_evidence', {}).get(field, '')
                row[field] = (
                    dict(value=value, evidence=[_source(page, quote)]) if _printed_value(value, quote) else None
                )
                if row[field] is None and value is not None:
                    row['missing_information'].append(field + ': printed evidence missing')
            if part.get('profile_role') is None:
                row['missing_information'].append('profile_role')
            if part.get('article_type') is None:
                row['missing_information'].append('article_type')
            for m in measurements:
                if m['occurrence'] != part['id']:
                    continue
                field, quote = _field_name(m['field']), m['evidence']
                if is_ditto(m['value']):
                    question('Ditto mark needs a source value', occurrence=part['id'], field=field, mark=m['value'])
                    continue
                if (
                    not _printed_value(m['value'], quote)
                    or m.get('unit')
                    and not rules.printed_unit(m['unit'], quote)
                    or m.get('bound') == 'maximum'
                    and 'max' not in rules.norm(quote)
                    or m.get('bound') == 'minimum'
                    and 'min' not in rules.norm(quote)
                ):
                    question('Unprinted measurement', occurrence=part['id'], measurement=m)
                    continue
                fact = dict(
                    value=m['value'],
                    unit=m.get('unit'),
                    bound=m.get('bound'),
                    condition=m.get('condition'),
                    evidence=[_source(m['source_page'], quote)],
                )
                if field == 'edge_spacing':
                    edge = deepcopy(m.get('edge_reference'))
                    if edge and edge.get('offset') is not None and not _printed_value(abs(edge['offset']), quote):
                        edge['offset'] = None
                    corrected = _edge_distance(dict(value=m['value'], unit=m.get('unit'), edge_reference=edge))
                    offset = (edge or {}).get('offset')
                    fact.update(
                        value=corrected['value'],
                        printed_value=m['value'],
                        edge_reference=edge,
                        offset_applied='none' if not offset else 'added' if offset > 0 else 'subtracted',
                    )
                    if corrected['value'] is None:
                        row['missing_information'].append('edge_spacing reference unresolved')
                if field == 'quantity':
                    basis = m.get('basis')
                    fact['per'] = basis if basis and rules.norm(basis) in rules.norm(quote) else None
                    if fact['per'] is None:
                        row['missing_information'].append('quantity basis')
                target = row if field in deliverables.FIELDS else row['other']
                if field in ('spacing', 'edge_spacing') and row['article_type'] != 'piece':
                    # Value has no piece assignment: keep the original printed fact without core-only metadata.
                    target = row['other']
                    fact = {
                        k: v for k, v in fact.items() if k not in ('edge_reference', 'printed_value', 'offset_applied')
                    }
                    fact['value'] = m['value']
                    row['missing_information'].append(field + ': piece assignment unresolved')
                previous = target.get(field)
                if previous is None:
                    target[field] = fact
                elif not deliverables._same(previous, fact, field):
                    if conflict := conflict_text(previous, fact, page, m['source_page']):
                        row['conflicts'].append(f'{field}: {conflict}')
                else:
                    previous['evidence'].extend(e for e in fact['evidence'] if e not in previous['evidence'])
            for field in deliverables.FIELDS:
                if row.get(field) is None and not (
                    field in ('spacing', 'edge_spacing') and row['article_type'] != 'piece'
                ):
                    row['missing_information'].append(field)
            row['missing_information'] = list(dict.fromkeys(row['missing_information']))
            for conflict in row['conflicts']:
                question(conflict, profile_id=row['profile_id'], occurrence=part['id'])
            for missing in row['missing_information']:
                question(missing, profile_id=row['profile_id'], occurrence=part['id'])
            rows.append(row)
        for number, edge in enumerate(obs['interfaces']):
            if edge['source'] not in local:
                continue
            if edge['target'] not in local:
                question('Interface crosses unidentified detail boundaries', interface=edge)
                continue
            if edge['relation'] == 'contact' or not edge['evidence'].strip():
                question('contact alone does not establish an assembly mechanism', interface=edge)
                continue
            if rules.view_feeds(drawing.get('view_type')) != 'assembly':
                question('Assembly view not established', interface=edge)
                continue
            relation = {
                'fixing': 'fixed',
                'bond': 'bonded',
                'support': 'supported',
                'clamping': 'clamped',
                'insertion': 'insertion',
            }[edge['relation']]
            participants = [
                dict(
                    article=ref(edge['source']),
                    role='fixed_part' if relation == 'fixed' else 'source',
                    occurrence_id=occurrence(edge['source']),
                ),
                dict(
                    article=ref(edge['target']),
                    role='host' if relation == 'fixed' else 'target',
                    occurrence_id=occurrence(edge['target']),
                ),
            ]
            missing = list(edge.get('missing_information', []))
            fastener = None
            if relation == 'fixed':
                screw = edge.get('fastener')
                path = edge.get('passes_through') or []
                host = edge.get('engages_in')
                if screw not in local:
                    missing.append('fastener occurrence unresolved')
                else:
                    valid_path = all(p in local and p != screw for p in path) and len(path) == len(set(path))
                    if not valid_path:
                        missing.append('fastener path references unresolved')
                    if host not in local or host == screw:
                        host = None
                    if not host:
                        missing.append('fastener engagement path unresolved')
                    if not path:
                        missing.append('fastener passes_through path unresolved')
                    fastener = dict(
                        article_id=parts[screw].get('article_id'),
                        type=edge.get('fastener_type'),
                        occurrence_id=occurrence(screw),
                        passes_through=[ref(p) for p in path] if valid_path else [],
                        path_occurrence_ids=[occurrence(p) for p in path] if valid_path else [],
                        engages_in=ref(host) if host else None,
                        engages_in_occurrence_id=occurrence(host) if host else None,
                        insertion_direction=edge.get('insertion_direction'),
                    )
                    if screw not in (edge['source'], edge['target']):
                        participants.append(dict(article=ref(screw), role='fastener', occurrence_id=occurrence(screw)))
            system = rules.system_part_of(
                [
                    dict(kind=local[p].get('profile_role') or 'part', label=local[p]['label'])
                    for p in (edge['source'], edge['target'])
                ]
            )
            if drawing.get('system_type') == 'semi-SG' and not system:
                question('semi-SG relation axis/system unresolved', interface=edge)
                continue
            for message in missing:
                question(message, interface=edge)
            assemblies.append(
                dict(
                    assembly_id=f'{did}:relation:{number}',
                    detail_id=did,
                    page=page,
                    view_type=drawing.get('view_type'),
                    relation=relation,
                    participants=participants,
                    fastener_assigned=fastener,
                    system_part=system,
                    evidence=[_source(page, edge['evidence'])],
                    evidence_status='visual',
                    inference_reason=edge['evidence'],
                    missing_information=missing,
                )
            )
        outputs.append(
            validate_output(
                dict(
                    catalogue=catalogue,
                    page=page,
                    detail_id=did,
                    title=drawing.get('title'),
                    view_type=drawing.get('view_type'),
                    system=dict(type=drawing.get('system_type'), evidence_status='visual'),
                    article_database=rows,
                    assembly_database=assemblies,
                    unresolved=[q['message'] for q in questions],
                )
            )
        )
    return outputs, questions


def export_pages(catalogue, results, out, errors=None):
    from facade_dspy.catalogue.articles import build_article_index

    data = out / 'data'
    internal = data / 'internal'
    outputs = []
    questions = []
    for result in results:
        rows, unresolved = detail_outputs(catalogue, result)
        outputs.extend(rows)
        questions.extend(unresolved)
    questions.extend(dict(page=int(page), message=message) for page, message in (errors or {}).items())
    questions.extend(article_table_review_questions(outputs, [], ()))
    adb, sdb = deliverables.build(catalogue, outputs)
    for name, value in [
        ('article_db', adb),
        ('assembly_db', sdb),
        ('questions', questions),
        ('review', deliverables.review_view(adb, sdb)),
    ]:
        dump(data / f'{name}.json', value)
    table_data = build_article_table(adb, [])
    dump(data / 'article_table.json', table_data)
    (out / 'article_table_summary.md').write_text(article_table_summary(table_data), encoding='utf-8')
    dump(internal / 'detail_outputs.json', outputs)
    dump(internal / 'article_database.json', [a for output in outputs for a in output['article_database']])
    dump(internal / 'assembly_database.json', [a for output in outputs for a in output['assembly_database']])
    dump(internal / 'article_occurrence_index.json', build_article_index(results))
    index = {}
    conflicted = {a['profile_id'] for a in adb['articles'] if a['conflicts']}
    # Only validated portable facts enter the dependency index; rejected raw observations stay internal.
    for output in outputs:
        for part in output['article_database']:
            if not part['profile_id']:
                continue
            row = index.setdefault(rules.article_key(part['profile_id']), dict(properties={}))
            for field in ('depth', 'width', 'height', 'thickness'):
                fact = part.get(field) or part['other'].get(field)
                if not fact or fact.get('value') is None:
                    continue
                for source in fact.get('evidence', []):
                    row['properties'].setdefault(field, []).append(
                        dict(
                            value=fact['value'],
                            unit=fact.get('unit'),
                            page=source['page'],
                            bound=fact.get('bound'),
                            condition=fact.get('condition'),
                            portable=not fact.get('condition') and part['profile_id'] not in conflicted,
                            evidence=source.get('text'),
                        )
                    )
    dump(internal / 'article_index.json', index)
    (internal / 'details').mkdir(parents=True, exist_ok=True)
    for n, output in enumerate(outputs):
        dump(internal / 'details' / f'{n:05}.json', output)
    return adb, sdb
