"""JSON views of committed article observations and assembly relationships."""

from collections import defaultdict
import re

from cwc_catalogue.postprocess.articles import field_name
from cwc_catalogue.knowledge import rules
from cwc_catalogue.postprocess.edge_spacing import as_printed, edge_limits
from cwc_catalogue.knowledge.fields import ARTICLE_FIELDS

FIXATION_POINT = re.compile('|'.join(map(re.escape, rules.knowledge('spacing_notation')['fixation_point_words'])), re.I)

def _kind(value):
    return rules.norm(value).replace('-', '_').replace(' ', '_')

def _edge_distance(measurement):
    """edge_spacing as end-to-centre mm through postprocess/edge_spacing.py, the one calculation.
    An interval keeps its two limits; a missing rail end applies to both ends."""

    value = measurement['value']
    reference = measurement.get('edge_reference') or {}
    values = value if isinstance(value, list) else [value]
    if len(values) == 2 and all(type(v) in (int, float) for v in values):
        values = sorted(values)  # a range printed high to low ('150-100') is the same range
    results = None
    # An offset linked from elsewhere that conflicts, or several rails' offsets for one value: unresolved.
    ambiguous = measurement.get('_offset_conflicts') or measurement.get('offset_per_rail')
    if not ambiguous and len(values) in (1, 2) and all(type(v) in (int, float) for v in values):
        results = edge_limits(values, measurement.get('unit'), as_printed(reference))
    distance = None if results is None else sorted(r['value'] for r in results)
    if distance is not None and not isinstance(value, list):
        distance = distance[0]
    return dict(
        measurement,
        value=distance,
        unit='mm' if distance is not None else measurement.get('unit'),
        source_value=value,
        source_unit=measurement.get('unit'),
        offset_applied=results[0]['offset_applied'] if results else None,
        calculation_status='unresolved_reference' if distance is None else 'end_to_centre',
    )

def article_fields(observations, measurements, tables):
    fields = {name: [] for name in ARTICLE_FIELDS}
    for occurrence in observations:
        for name in ('quantity', 'material', 'finish', 'color'):
            if occurrence.get(name) is not None:
                fields[name].append(
                    dict(
                        value=occurrence[name],
                        provenance=occurrence['provenance'],
                        occurrence_id=occurrence['canonical_id'],
                    )
                )
    for measurement in measurements:
        name = field_name(measurement['property'])
        if name == 'edge_spacing':
            fields[name].append(_edge_distance(measurement))
        elif name in fields:
            fields[name].append(measurement)
    for table in tables:
        for cell in table['fields']:
            name = field_name(cell['header'])  # its column header, by knowledge/field_names.json ('Qty')
            if name not in fields or cell['value'] is None:
                continue
            fact = dict(
                value=cell['value'],
                unit=cell['unit'],
                provenance=table['provenance'],
                source_header=cell['header'],
                footnotes=table['footnotes'],
            )
            # A table value alone does not identify a rail end or its reference line.
            if name == 'edge_spacing':
                fact.update(value=None, source_value=cell['value'], calculation_status='unresolved_reference')
            fields[name].append(fact)
    for name in ('material', 'finish', 'color'):
        values = {rules.norm(fact['value']): fact['value'] for fact in fields[name]}
        fields[name + '_observations'] = fields[name]
        fields[name] = next(iter(values.values())) if len(values) == 1 else None
    return fields

SPACED = ('spacing', 'edge_spacing')

def _used_with(claim, detail):
    """Parts printed as used together (ADR 3.6): an 'other' relation the reader names 'used with', or any 'other'
    relation printed in words in a table (a table pairing parts: the reading rule records nothing else there),
    whatever words the reader added to it (review 2026-12-16)."""
    words = ' '.join(str(claim.get('relation_clarification') or '').casefold().split())
    printed_table = claim.get('basis') == 'explicit_text' and detail.get('view_type') == 'table'
    return words.startswith('used with') or printed_table

def _pass_on_counts(by_subject, nodes):
    """A count printed for unnumbered fixation points ('for each side minimum 2 fixation points') is the count of the
    numbered pieces placed at those points: the ones of the same detail set out by a spacing or an edge
    distance. A piece laid along the rail (no spacing) is not counted, nor one with a count of its own; the count
    keeps its bound and its per. The count of any other unnumbered part ('4 screws per cleat') is that part's."""
    placed = {
        subject for subject, found in by_subject.items() if any(field_name(m['property']) in SPACED for m in found)
    }
    # the pieces with a count of their own, before any count is passed on: every point's count reaches them all
    counted = {s for s, found in by_subject.items() if any(field_name(m['property']) == 'quantity' for m in found)}
    for subject, found in list(by_subject.items()):
        point = nodes.get(subject)
        if not point or point.get('article_id'):
            continue
        if not FIXATION_POINT.search(f"{point['kind']} {point['label']}".replace('_', ' ')):
            continue
        counts = [m for m in found if field_name(m['property']) == 'quantity' and m.get('per')]
        pieces = [
            n
            for n in nodes.values()
            if n['canonical_id'] in placed
            and n.get('article_id')
            and n['canonical_detail_id'] == point['canonical_detail_id']
            and n['canonical_id'] not in counted
        ]
        for count in counts:
            for piece in pieces:
                by_subject[piece['canonical_id']].append(
                    dict(count, canonical_subject_id=piece['canonical_id'], passed_on_from=subject)
                )

NOT_PUBLISHED = set(rules.field_names('constraint_angle')['not_published'])

def published(measurements):
    """The measurements an output may hold: an angle measured on the drawing (drawn_angle) is read only to keep
    it out of the constraint angle, and is never published (engineer 2026-12-14)."""
    return [m for m in measurements if field_name(m['property']) not in NOT_PUBLISHED]

def build_databases(components, entities, details, measurements, relations):
    measurements = published(measurements)
    detail_by_id = {detail['canonical_id']: detail for detail in details}
    nodes = {node['canonical_id']: node for node in entities}
    by_subject = defaultdict(list)
    for measurement in measurements:
        by_subject[measurement['canonical_subject_id']].append(measurement)
    _pass_on_counts(by_subject, nodes)
    by_article = defaultdict(list)
    for node in entities:
        if _kind(node['kind']) in rules.NON_COMPONENT_KINDS or node['entity_class'] in {
            'connection',
            'machining_feature',
        }:
            continue
        by_article[node['canonical_component_id'] or node['canonical_id']].append(node)
    article_ids = {component['canonical_id']: component for component in components}
    articles = []
    for key in dict.fromkeys([*article_ids, *by_article]):
        occurrences = by_article[key]
        source_rows = article_ids.get(key, {}).get('observations', [])
        table_observations = [
            dict(
                literal_article_id=row['literal_article_id'],
                title=row.get('title'),
                column_name=row.get('column_name'),
                footnotes=row['footnotes'],
                provenance=row['provenance'],
                fields=[dict(header=h, unit=u, value=v) for h, u, v in zip(row['headers'], row['units'], row['cells'])],
            )
            for row in source_rows
            if row['kind'] == 'table_reference'
        ]
        literal = next((node['article_id'] for node in occurrences if node['article_id']), None)
        if not literal and source_rows:
            literal = source_rows[0]['literal_article_id']
        roles = {node.get('profile_role') or node['kind'] for node in occurrences}
        roles.update(
            cell['value']
            for table in table_observations
            for cell in table['fields']
            if rules.norm(cell['header']) in {'profile role', 'profile class'} and cell['value']
        )
        article_measurements = [m for node in occurrences for m in by_subject[node['canonical_id']]]
        positioned = [dict(node, context=detail_by_id[node['canonical_detail_id']]) for node in occurrences]
        articles.append(
            dict(
                profile_id=literal,
                profile_role=next(iter(roles)) if len(roles) == 1 else None,
                record_id=key,
                occurrences=positioned,
                profile_geometry=[
                    dict(
                        occurrence_id=node['canonical_id'],
                        provenance=node['provenance'],
                        drawing_refs=node['context']['drawing_refs'],
                    )
                    for node in positioned
                    if node['context'].get('view_type') == 'profile_2d'
                ],
                table_observations=table_observations,
                measurements=article_measurements,
                **article_fields(occurrences, article_measurements, table_observations),
            )
        )

    assemblies = []
    for claim in relations:
        source, target = (nodes[claim[f'canonical_{side}_id']] for side in ('source', 'target'))
        relation = rules.RELATION_OF.get(claim['canonical_predicate'], 'other')
        if relation == 'other' and _used_with(claim, detail_by_id.get(source['canonical_detail_id']) or {}):
            relation = 'used_with'
        fastener = nodes.get(claim.get('canonical_fastener_id'))
        if relation == 'fixed' and fastener is None:
            endpoints = [target] if claim['canonical_predicate'] == 'fastened_by' else [source, target]
            candidates = [node for node in endpoints if rules.is_fastener(node)]
            fastener = candidates[0] if len(candidates) == 1 else None
        assignment = None
        if (
            relation == 'fixed'
            and fastener
            and rules.is_fastener(fastener)
            and fastener['canonical_detail_id'] == source['canonical_detail_id'] == target['canonical_detail_id']
        ):
            assignment = dict(
                profile_id=fastener['article_id'],
                type=fastener['kind'],
                label=fastener['label'],
                occurrence_id=fastener['canonical_id'],
                provenance=fastener['provenance'],
            )
        assemblies.append(
            dict(
                claim,
                relation=relation,
                fastener_assigned=assignment,
                clarification=(claim.get('relation_clarification') or claim['evidence'] or claim['predicate'])
                if relation == 'other'
                else None,
                source_component=source,
                target_component=target,
                context=detail_by_id[source['canonical_detail_id']],
            )
        )
    return articles, assemblies
