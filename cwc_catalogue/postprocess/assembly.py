"""Per-detail output: ARTICLE DATABASE + ASSEMBLY DATABASE for every detail (schema.DetailOutput).

Built deterministically from the committed, verified extraction (no model call):
- articles: every part shown in the detail, with depth / edge_spacing / spacing / quantity /
  material / finish / color and all else found, taken from the detail first and then from linked
  records on other pages (tables, profile sheets), always with the source page;
- system: CC, semi-SG or SG as the model read it from the parts of the detail; an assembly detail it gave none is SG;
- angles: every angle printed in the drawing, between the two parts its arms reach or for the whole detail;
- assemblies: only graph-eligible (verified, undisputed) relationships, typed as
  clamped / bonded / fixed / supported / movement / insertion / sealed / composed / used_with / other, with
  fastener_assigned only for 'fixed'. Everything that cannot be stated with evidence goes to missing_information/unresolved.
"""

import re
from collections import Counter

from pydantic import ValidationError

from cwc_catalogue.postprocess import articles as article_index
from cwc_catalogue.postprocess.angles import ANGLE_PROPERTIES, angle_fact, angle_key, angle_values
from cwc_catalogue.postprocess.conflicts import find_conflict, is_ditto, place_of, value_key
from cwc_catalogue.postprocess.source_order import DRAWING, fact_level
from cwc_catalogue.postprocess.lengths import LENGTH_FIELDS, comparison_key, is_repeat_span
from cwc_catalogue.knowledge.numbers import parse_length
from cwc_catalogue.knowledge import rules
from cwc_catalogue.postprocess.catalogue_databases import article_fields
from cwc_catalogue.core.storage import objecthash
from cwc_catalogue.contracts.schema import ArticleRecord, AssemblyRecord, validate_output
from cwc_catalogue.knowledge.fields import MEASURED_FIELDS, OWN_FIELDS

FIELDS = MEASURED_FIELDS
ROLE_BY_PREDICATE = {
    'fastened_by': ('fixed_part', 'fastener'),
    'fixed_to': ('fixed_part', 'host'),
    'clamped_by': ('clamped_part', 'clamping_part'),
    'bonded_to': ('bonded_part', 'substrate'),
    'supports': ('support', 'supported_part'),
    'supported_by': ('supported_part', 'support'),
    'inserted_into': ('inserted_part', 'host'),
    'clipped_into': ('inserted_part', 'host'),
    'moves_relative_to': ('moving_part', 'reference_part'),
    'seals_against': ('seal', 'sealed_part'),
}

def _ref(provenance, kind='detail', text=None):
    box = (provenance or {}).get('bbox')
    return dict(page=provenance['pdf_page'], kind=kind, bbox=box if box and len(box) == 4 else None, text=text)

def _fact_ref(fact):
    if fact.get('provenance'):
        kind = 'table' if fact.get('source_header') else 'detail'
        return _ref(fact['provenance'], kind, fact.get('evidence') or fact.get('source_header'))
    return dict(page=fact['page'], kind='other', bbox=None, text=f"linked article {fact.get('linked_from')}")

def _clean(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, list) and all(isinstance(v, (int, float)) for v in value):
        return [float(v) for v in value]
    return value if isinstance(value, (str, bool)) or value is None else str(value)

def _merge_bounds(facts):
    """A minimum and a maximum printed for the same place - same occurrence, page, rail, rail end, condition
    and datum - are the two limits of one range, not two conflicting values: they become one interval.
    Any catalogue: "Min 100 / Max 150" at a rail end is the range 100-150."""

    def place(fact):
        return (
            fact.get('canonical_subject_id') or fact.get('occurrence_id'),
            (fact.get('provenance') or {}).get('pdf_page'),
            *_installation_place(fact),
        )

    def millimetres(fact):
        parsed = parse_length(fact['value'], fact.get('unit') or 'mm')
        return parsed[0] if parsed else None

    limits = {}
    for fact in facts:
        if fact.get('bound') in ('minimum', 'maximum') and type(fact.get('value')) in (int, float):
            limits.setdefault(place(fact), {}).setdefault(fact['bound'], []).append(fact)
    merged, used = [], set()
    for found in limits.values():
        # The same limit read more than once (in one unit or two) is one limit; all its readings are used.
        lows, highs = found.get('minimum', []), found.get('maximum', [])
        if len({millimetres(f) for f in lows}) != 1 or len({millimetres(f) for f in highs}) != 1:
            continue
        low, high = lows[:1], highs[:1]
        # The two limits may be printed in different units: they are compared, and kept, in mm.
        same_unit = low[0].get('unit') == high[0].get('unit')
        values = [low[0]['value'], high[0]['value']] if same_unit else [millimetres(low[0]), millimetres(high[0])]
        if None not in values and values[0] <= values[1]:
            used.update(id(f) for f in lows + highs)
            merged.append(
                dict(
                    low[0],
                    value=values,
                    unit=low[0].get('unit') if same_unit else 'mm',
                    bound='interval',
                    source_value=[
                        low[0].get('source_value', low[0]['value']),
                        high[0].get('source_value', high[0]['value']),
                    ],
                    equivalent_evidence=list({str(ref): ref for ref in map(_fact_ref, lows + highs)}.values()),
                )
            )
    return merged + [fact for fact in facts if id(fact) not in used]

def _pick(facts, occurrence_ids, field=None, table_first=False, sheets=frozenset()):
    """Facts printed for this occurrence first, then the rest; returns (chosen, conflicting values).
    table_first: an article's own fields (depth, material, finish, color...) follow the source order (rule 2.1,
    source_order.py): its article table first, then a profile sheet (sheets: occurrences drawn alone, profile_2d);
    a drawing that prints another value is a conflict, not the answer."""
    first = sorted((f for f in facts if fact_level(f, sheets) < DRAWING), key=lambda f: fact_level(f, sheets))
    first = first if table_first else []
    local = [
        f
        for f in facts
        if f not in first
        and (f.get('canonical_subject_id') in occurrence_ids or f.get('occurrence_id') in occurrence_ids)
    ]
    ordered = first + local + [f for f in facts if f not in first and f not in local]
    usable = [
        f
        for f in ordered
        if (f.get('value') is not None or f.get('source_value') is not None) and not is_ditto(f.get('value'))
    ]
    if not usable:
        return None, []
    values = {}
    for fact in usable:
        value, unit = fact.get('value'), fact.get('unit')
        # a length in mm; any other value by its printed meaning ('stainless' is 'stainless steel', conflicts.value_key)
        key = (
            comparison_key(field, value, unit, fact.get('bound')) if field in LENGTH_FIELDS else value_key(field, fact)
        )
        values.setdefault((key, fact.get('per')), fact)
    chosen = usable[0]
    if field in LENGTH_FIELDS and len(usable) > 1:
        key = comparison_key(field, chosen.get('value'), chosen.get('unit'), chosen.get('bound'))
        evidence = list(chosen.get('equivalent_evidence') or [])
        for fact in usable:
            if comparison_key(field, fact.get('value'), fact.get('unit'), fact.get('bound')) == key:
                for ref in fact.get('equivalent_evidence') or [_fact_ref(fact)]:
                    if ref not in evidence:
                        evidence.append(ref)
        chosen = dict(chosen, equivalent_evidence=evidence)
    if len(values) < 2:
        return chosen, []
    if field is None or field in OWN_FIELDS:
        conflict = find_conflict(field, [(fact, None) for fact in usable])  # pages from each fact
        return chosen, [conflict] if conflict else []
    # An installation or other measured value belongs to a place (rail, rail end, condition, datum): values at
    # different places are each that place's value, not a conflict.
    conflicts, places = [], {}
    for fact in usable:
        places.setdefault(_installation_place(fact), []).append(fact)
    for group in places.values():
        same = (
            len({(comparison_key(field, o.get('value'), o.get('unit'), o.get('bound')), o.get('per')) for o in group})
            < 2
        )
        conflict = None if same else find_conflict(field, [(other, None) for other in group])  # 150 mm = 15 cm
        if conflict:
            conflicts.append(dict(conflict, place=place_of(group[0])))  # read back at its place (merge._row_readings)
    return chosen, conflicts

def _other_places(facts, chosen, field):
    """{name: fact} for each other place (condition, rail, rail end) where this article's value differs from
    the chosen one: an article record holds one value per field, so these are kept in 'other' under their
    place instead of being dropped."""

    def claim(fact):
        return comparison_key(field, fact.get('value'), fact.get('unit'), fact.get('bound')), fact.get('per')

    here, value = _installation_place(chosen), claim(chosen)
    found = {}
    for fact in facts:
        if fact.get('value') is None or is_ditto(fact.get('value')):
            continue
        # A place that may be the chosen one is a conflict (listed by _pick), not another place's value.
        if _same_place(_installation_place(fact), here) or claim(fact) == value:
            continue
        end = (fact.get('edge_reference') or {}).get('rail_end')
        parts = (fact.get('condition'), fact.get('rail'), end, fact.get('datum') and f'datum {fact["datum"]}')
        where = ', '.join(str(part) for part in parts if part)
        if fact.get('per'):
            where += f'; per {fact["per"]}'
        found.setdefault(f'{field} ({where})', fact)
    return found

def _installation_place(fact):
    """Where an installation value is printed, as the deliverables compare it (conflicts.place_of)."""
    return tuple(place_of(fact))

def _same_place(left, right):
    """The same place as printed: rail, rail end, condition and datum all equal. A part the catalogue does
    not print is null, a place of its own: '2 per half-trans.' with no condition does not conflict with
    '2 per trans.' under a printed one."""
    return left == right

def _value(fact, **extra):
    return dict(
        value=_clean(fact.get('value')),
        unit=fact.get('unit'),
        bound=fact.get('bound'),
        condition=fact.get('condition'),
        datum=fact.get('datum'),
        evidence=fact.get('equivalent_evidence') or [_fact_ref(fact)],
        **extra,
    )

def _edge(fact):
    """offset_applied comes from the edge_spacing calculation (catalogue_databases._edge_distance). An offset
    printed without its own unit is in the printed value's unit (source_unit), kept as offset_unit."""
    reference = fact.get('edge_reference')
    if reference and reference.get('offset') is not None and not reference.get('offset_unit'):
        reference = dict(reference, offset_unit=fact.get('source_unit'))
    return _value(
        fact,
        edge_reference=reference,
        rail=fact.get('rail'),
        printed_value=_clean(fact.get('source_value')),
        offset_applied=fact.get('offset_applied'),
    )

def _number_only(node, role):
    """The label prints no name: only the article number, a size or a note ('A100 9 mm', 'A100 (Black)')."""
    head = re.split(r'[(,;]', node.get('label') or '', maxsplit=1)[0].replace(node.get('article_id') or '\0', '')
    return bool(role) and not re.search(r'[^\W\d_]{3}', head)

def _label(node, used):
    base = node.get('label') or node.get('kind') or 'part'
    label = base if base not in used else f"{base} ({node['id']})"
    used.add(label)
    return label

def _article(record, nodes, index, used, sheets=frozenset()):
    node = nodes[0]
    record = article_index.for_occurrence(record, node, index)
    role = node.get('profile_role')
    ids = {n['canonical_id'] for n in nodes}
    printed = _printed_identity(record, node)
    # The name printed for the part (the reader copies it from its table entry, label or description);
    # a drawn fixation point keeps that kind for the per-side counts. Never classified from its words.
    name = role or ('fixation_point' if node.get('kind') == 'fixation_point' else None)
    clarification = None
    if name is None:
        drawn = node.get('kind') or node.get('label')
        clarification = drawn if printed else f'role not printed; drawn part read as {drawn}'
    item = dict(
        profile_id=article_index.linked_id(record, index),
        # A label that prints no name takes the name printed for the part (profile_role).
        label=_label(dict(node, label=f"{role} ({node['label']})") if _number_only(node, role) else node, used),
        occurrence_id=node['canonical_id'],
        profile_role=name or 'other',
        role_clarification=clarification,
        system=[],
        sources=[],
        conflicts=[],
        other={},
        places={},
        missing_information=[],
    )
    for field in FIELDS:
        facts = article_index.linked_facts(record, index, field)
        if field in article_index.INSTALLATION_FIELDS:
            facts = [f for f in facts if f.get('canonical_subject_id') in ids or f.get('occurrence_id') in ids]
        if field == 'spacing':
            facts = [fact for fact in facts if not is_repeat_span(fact.get('value'))]
        if field == 'quantity':
            # A count is a measurement of the part: a quantity drawn or a table cell's (read in other, 'Qty') is
            # kept in the internal record only.
            facts = [f for f in facts if 'canonical_subject_id' in f]
        if field in ('edge_spacing', 'spacing'):
            facts = _merge_bounds(facts)
        own = field not in article_index.INSTALLATION_FIELDS
        fact, conflicts = _pick(facts, ids, field, table_first=own, sheets=sheets)
        if fact is None:
            item['missing_information'].append(field)
            continue
        item[field] = _edge(fact) if field == 'edge_spacing' else _value(fact, rail=fact.get('rail'))
        if field == 'spacing':
            if not fact.get('rail') or not fact.get('unit'):
                item['missing_information'].append('spacing rail or unit unresolved')
        if field == 'edge_spacing' and fact.get('value') is None:
            item['missing_information'].append('edge_spacing reference line/rail end unresolved')
        if field == 'quantity':
            item[field].update(
                per=fact.get('per'),
                per_article=fact.get('per_article'),
                per_occurrence_id=fact.get('per_occurrence_id'),
            )
            if (fact.get('per') or fact.get('per_node_id')) and not fact.get('per_occurrence_id'):
                item['missing_information'].append('quantity reference occurrence unresolved')
        item['conflicts'] += [dict(c, field=field) for c in conflicts]
        if field in article_index.INSTALLATION_FIELDS:
            # the value printed at another place (rail, rail end, condition): a reading of the field there, compared
            # with the other details' readings at that place (merge._places)
            for other in _other_places(facts, fact, field).values():
                placed = _edge(other) if field == 'edge_spacing' else _value(other, rail=other.get('rail'))
                if field == 'quantity':
                    placed['per'] = other.get('per')
                item['places'].setdefault(field, []).append(placed)
    for field in ('material', 'finish', 'color'):
        facts = [
            dict(value=n[field], provenance=n['provenance'], occurrence_id=n['canonical_id'])
            for n in nodes
            if n.get(field)
        ] + list(record.get(field + '_observations') or [])
        fact, conflicts = _pick(facts, ids, field, table_first=True, sheets=sheets)
        if fact is None:
            item['missing_information'].append(field)
        else:
            item[field] = _value(fact)
            item['conflicts'] += [dict(c, field=field) for c in conflicts]
    for table in record.get('table_observations', []):
        for cell in article_index.property_cells(table):
            header = article_index.field_name(cell['header'])
            if not cell['value'] or is_ditto(cell['value']) or header in item['other']:
                continue
            item['other'][header] = dict(
                value=_clean(cell['value']),
                unit=cell.get('unit'),
                # A count or spacing is printed for the setting its table's title names.
                condition=table.get('title') if header in article_index.INSTALLATION_FIELDS else None,
                evidence=[_ref(table['provenance'], 'table', cell['header'])],
            )
    for field in article_index.other_fields(record, index):
        facts = article_index.linked_facts(record, index, field)
        fact, conflicts = _pick(facts, ids, field, table_first=True, sheets=sheets)
        if fact is not None:
            item['other'][field] = _value(fact, rail=fact.get('rail'))
            item['conflicts'] += [dict(c, field=field) for c in conflicts]
            places = _other_places(facts, fact, field).items()
            item['other'].update({name: _value(other, rail=other.get('rail')) for name, other in places})
    for n in nodes:
        item['sources'].append(_ref(n['provenance'], 'detail', n.get('callout') or n.get('label')))
    for t in record.get('table_observations', []):
        item['sources'].append(
            _ref(t['provenance'], 'table', ' | '.join(str(f['value']) for f in t['fields'] if f['value']))
        )
    for link in record.get('linked', []):
        item['sources'] += [
            dict(page=p, kind='other', bbox=None, text=f"linked article {link['article_key']}") for p in link['pages']
        ]
    if record.get('link_status') == 'variant_unresolved':
        item['missing_information'].append('variant not identified: ' + ', '.join(record.get('variant_candidates', [])))
    item['evidence_status'] = 'explicit' if printed else 'visual'
    if not printed:
        item['inference_reason'] = 'part drawn in the detail without a printed article ID'
    if not printed or not record.get('profile_id'):
        item['missing_information'].append('article id not printed')
    return item

def _printed_identity(record, node):
    """The part is identified in print: its article ID is printed (not inferred), a table lists it, or its name
    is printed beside it (the reader marks that explicit)."""
    named = node.get('evidence_status') == 'explicit'
    return bool(record.get('profile_id')) or bool(record.get('table_observations')) or named

def _relation(claim, refs, local_nodes, article_rows, system_type, unresolved, shared_fasteners=()):
    predicate = claim['canonical_predicate']
    relation = claim.get('relation') or rules.RELATION_OF.get(predicate, 'other')
    source, target = claim['source_component'], claim['target_component']
    if source['canonical_id'] not in refs or target['canonical_id'] not in refs:
        unresolved.append(f"{claim['claim_id']}: relationship endpoint is not a component")
        return None
    roles = ROLE_BY_PREDICATE.get(predicate, ('source', 'target'))
    participants = [(local_nodes[p['node_id']], p['role']) for p in claim.get('participants') or []]
    participants = participants or [(source, roles[0]), (target, roles[1])]
    if any(node['canonical_id'] not in refs for node, _ in participants):
        unresolved.append(f"{claim['claim_id']}: assembly participant is not an exported component")
        return None
    item = dict(
        assembly_id=claim['claim_id'],
        detail_id=claim['context']['canonical_id'],
        page=claim['provenance']['pdf_page'],
        view_type=claim['context'].get('view_type'),
        relation=relation,
        participants=[
            dict(
                article=refs[node['canonical_id']],
                role=role,
                occurrence_id=node['canonical_id'],
                name=node.get('label') or node.get('kind') or 'part',
            )
            for node, role in participants
        ],
        evidence=[_ref(claim['provenance'], 'detail', claim.get('evidence'))],
        conditions=[claim['condition']] if claim.get('condition') else [],
        missing_information=[],
        other=dict(predicate=dict(value=claim['predicate'], evidence=[])),
    )
    if relation == 'other':
        item['relation_clarification'] = (
            claim.get('relation_clarification') or claim.get('clarification') or claim['predicate']
        )
    if claim['basis'] == 'explicit_text':
        item['evidence_status'] = 'explicit'
    else:
        item['evidence_status'] = 'visual'
        item['inference_reason'] = claim.get('evidence') or 'read from the drawing'
    path = [local_nodes[i] for i in (claim.get('passes_through') or []) if i in local_nodes]
    engages = local_nodes.get(claim.get('engages_in'))
    fastener = claim.get('fastener_assigned')
    if relation == 'fixed':
        if fastener and fastener['occurrence_id'] in refs:
            node = next(n for n in local_nodes.values() if n['canonical_id'] == fastener['occurrence_id'])
            fastener_article = article_rows[node['canonical_id']]
            scoped_fields = ('edge_spacing', 'spacing', 'quantity')
            if node['canonical_id'] in shared_fasteners and any(fastener_article[field] for field in scoped_fields):
                item['missing_information'].append('article measurements not assigned to a specific fixing')
                fastener_article = dict.fromkeys(scoped_fields)
            path_ids = [n['canonical_id'] for n in path if n['canonical_id'] in refs]
            engagement_id = engages['canonical_id'] if engages and engages['canonical_id'] in refs else None
            item['fastener_assigned'] = dict(
                article_id=fastener.get('profile_id'),
                type=fastener.get('label') or fastener.get('type'),  # as the reader read it
                occurrence_id=node['canonical_id'],
                size=claim.get('fastener_size'),
                passes_through=[refs[ident] for ident in path_ids],
                path_occurrence_ids=path_ids,
                engages_in=refs.get(engagement_id),
                engages_in_occurrence_id=engagement_id,
                insertion_direction=claim.get('insertion_direction'),
                position=claim.get('fastener_position'),
                edge_spacing=fastener_article['edge_spacing'],
                spacing=fastener_article['spacing'],
                quantity=fastener_article['quantity'],
                distance_offset=[
                    dict(
                        value=o['value'],
                        unit=o['unit'],
                        from_datum=o['from_datum'],
                        to_datum=o['to_datum'],
                        evidence=[_ref(dict(claim['provenance'], bbox=o['bbox']), 'detail', o['evidence'])],
                    )
                    for o in claim.get('distance_offsets') or []
                ],
            )
            if not engagement_id:
                item['missing_information'].append('fastener engagement part not stated')
        else:
            item['missing_information'].append('fastener not identified')
    item['system_part'] = system_type  # the detail's system as the reader read it
    return item

def _angle(measurement, refs, nodes, unresolved):
    """An angle printed in the drawing (subject: the detail), between the two exported parts its arms reach; when
    they are not both exported parts, for the detail with the note in unresolved."""
    if (key := angle_key(measurement.get('value'), measurement.get('unit'))) is not None:
        value = angle_fact(key, measurement.get('bound') or 'exact')
    elif several := angle_values(measurement):  # the angles printed together, 'a | b'
        value = dict(value=' | '.join(text for _, text in several), unit=None, bound=None)
    else:  # kept as printed
        value = dict(value=measurement.get('value'), unit=measurement.get('unit'), bound=measurement.get('bound'))
    between = measurement.get('canonical_between')
    if between and not all(ref in refs for ref in between):
        unresolved.append(f"angle {measurement.get('value')}: the parts it is between are not exported parts")
        between = None
    return dict(
        value,
        between=[
            dict(article=refs[ref], occurrence_id=ref, name=nodes[ref].get('label') or nodes[ref].get('kind') or 'part')
            for ref in between
        ]
        if between
        else None,
        evidence=[_ref(measurement['provenance'], 'detail', measurement.get('evidence'))],
    )

def _table_outputs(catalogue, records, index, sheets=frozenset()):
    """Retain explicit table rows as article observations, including table-only parts."""
    outputs = []
    for record in records:
        for table in record.get('table_observations', []):
            provenance = table['provenance']
            ident = 'table-row:' + objecthash([record['record_id'], table])[:24]
            cells = list(article_index.property_cells(table))
            label = (
                ' '.join(
                    str(cell['value'])
                    for cell in cells
                    if rules.norm(cell['header']) in ('description', 'name', 'designation')
                    and cell['value'] is not None
                )
                or table.get('column_name')  # 'Inner gasket': the column's name is its articles'
                or record['profile_id']
            )
            node = dict(
                id=ident,
                canonical_id=ident,
                canonical_detail_id=ident,
                label=label,
                kind=label,
                article_id=record['profile_id'],
                callout=record['profile_id'],
                provenance=provenance,
                bbox=provenance.get('bbox'),
                material=None,
                finish=None,
                color=None,
            )
            scoped = dict(
                record,
                occurrences=[node],
                table_observations=[table],
                measurements=[],
                **article_fields([], [], [table]),
            )
            row = ArticleRecord.model_validate(_article(scoped, [node], index, set(), sheets)).model_dump()
            outputs.append(
                validate_output(
                    dict(
                        catalogue=catalogue,
                        page=provenance['pdf_page'],
                        detail_id=ident,
                        title='Article table row',
                        view_type='table',
                        system=dict(type=None, evidence_status='unresolved'),
                        article_database=[row],
                        assembly_database=[],
                        unresolved=[],
                    )
                )
            )
    return outputs

def detail_outputs(
    catalogue,
    details,
    entities,
    article_database,
    assembly_database,
    index,
    references=(),
    profile_regions=(),
    measurements=(),
):
    """One validated DetailOutput per source detail, plus the issues found while building them.
    profile_regions: regions read as profile drawings (page_kind), whatever each drawing on them shows.
    measurements: the reading's; an angle printed for a detail is one of the detail's angles."""
    outputs, issues = [], []
    angles_of = {}
    for m in measurements:
        if article_index.field_name(m['property']) in ANGLE_PROPERTIES:
            angles_of.setdefault(m['canonical_subject_id'], []).append(m)
    # Profile sheets, second only to an article table as a source: an article drawn alone (profile_2d), or any
    # drawing on a page of profile drawings (often under a 'Profiles' heading).
    on_profile_pages = {d['canonical_id'] for d in details if d['provenance'].get('region_id') in set(profile_regions)}
    sheets = {g['occurrence_id'] for record in article_database for g in record.get('profile_geometry', [])}
    sheets |= {
        o['canonical_id']
        for record in article_database
        for o in record.get('occurrences', [])
        if o.get('canonical_detail_id') in on_profile_pages
    }
    by_detail = {}
    for record in article_database:
        for occurrence in record.get('occurrences', []):
            by_detail.setdefault(occurrence['canonical_detail_id'], {}).setdefault(record['record_id'], (record, []))[
                1
            ].append(occurrence)
    for detail in details:
        if detail.get('record_class') == 'synthetic_review_bucket':
            continue
        did = detail['canonical_id']
        nodes = [e for e in entities if e['canonical_detail_id'] == did]
        claims = [claim for claim in assembly_database if claim['context']['canonical_id'] == did]
        # The system type is the model's reading of the detail's parts (CC: pressure plate or cover cap; semi-SG: one
        # of them with structural silicone); it is never
        # computed from part names. An assembly detail without them is SG (engineer); other views keep null.
        assembly_view = rules.view_feeds(detail.get('view_type')) == 'assembly'
        system_type = (detail.get('system_type') or 'SG') if assembly_view else None
        computed = dict(type=system_type, evidence=[], evidence_status='visual' if system_type else 'unresolved')
        unresolved = []
        used, refs, rows = set(), {}, []
        for record, occurrence in ((r, o) for r, items in by_detail.get(did, {}).values() for o in items):
            try:
                row = ArticleRecord.model_validate(_article(record, [occurrence], index, used, sheets)).model_dump()
            except ValidationError as error:
                unresolved.append(
                    f"article {record.get('profile_id') or occurrence['label']}: {error.errors()[0]['msg']}"
                )
                continue
            row['system'] = [system_type] if system_type else []
            rows.append(row)
            refs[occurrence['canonical_id']] = row['profile_id'] or row['label']
        local_nodes = {e['id']: e for e in nodes}
        article_rows = {row['occurrence_id']: row for row in rows}
        fixing_fasteners = Counter(
            claim['fastener_assigned']['occurrence_id']
            for claim in claims
            if claim['graph_eligible'] and claim.get('fastener_assigned')
        )
        shared_fasteners = {key for key, count in fixing_fasteners.items() if count > 1}
        assemblies, pending = [], []
        # A profile drawing shows the article with the parts fitted to it (a cleat inside, a gasket on it, a
        # printed "assembly with ..."): its verified relations are an assembly, like any section. Only a table
        # feeds the Article DB alone, but for the relations it prints (a table pairing parts: 'used with'). knowledge/
        # system_profiles.json still routes profile_2d to 'article': it is a reading-contract input, so it changes
        # only together with a re-read.
        view = detail.get('view_type')
        feeds = 'assembly' if view == 'profile_2d' else rules.view_feeds(view)
        for claim in claims:
            if feeds == 'article' and claim['basis'] != 'explicit_text':
                # Step 6: a single-article drawing or a table feeds the Article DB only.
                unresolved.append(
                    f"{claim['claim_id']}: relationship on a {detail.get('view_type')} view is not an assembly"
                )
                continue
            if not claim['graph_eligible']:
                unresolved.append(
                    f"{claim['claim_id']} {claim['source']} -{claim['predicate']}-> {claim['target']}: "
                    f"{claim['relationship_status']} ({', '.join(claim['status_reasons'])})"
                )
                continue
            for problem in rules.assembly_issues(claim, local_nodes):
                unresolved.append(f"{claim['claim_id']}: {problem}")
            item = _relation(claim, refs, local_nodes, article_rows, system_type, unresolved, shared_fasteners)
            if item is not None:
                pending.append(item)
        for item in pending:
            try:
                assemblies.append(AssemblyRecord.model_validate(item).model_dump())
            except ValidationError as error:
                unresolved.append(f"{item['assembly_id']}: {error.errors()[0]['msg']}")
        by_canonical = {e['canonical_id']: e for e in nodes}
        angles = [_angle(m, refs, by_canonical, unresolved) for m in angles_of.get(did, [])]
        unresolved += [
            f"reference '{r['quote']}' unresolved"
            for r in references
            if r['from_detail'] == did and r['status'] == 'unresolved'
        ]
        output = dict(
            catalogue=catalogue,
            page=detail['provenance']['pdf_page'],
            detail_id=did,
            title=detail.get('title'),
            view_type=detail.get('view_type'),
            profile_sheet=detail['canonical_id'] in on_profile_pages,
            position=detail.get('position'),
            system=computed,
            article_database=rows,
            assembly_database=assemblies,
            angles=angles,
            unresolved=unresolved,
        )
        try:
            outputs.append(validate_output(output))
        except (ValidationError, ValueError) as error:
            issues.append(
                dict(
                    category='detail_output_invalid',
                    detail_id=did,
                    message=str(error)[:500],
                    provenance=detail['provenance'],
                )
            )
    outputs.extend(_table_outputs(catalogue, article_database, index, sheets))
    return outputs, issues

def file_name(output):
    local = re.sub(r'[^A-Za-z0-9]+', '_', output['detail_id'].split(':')[-1])[:40]
    return f"p{output['page']:04}_{local}.json"
