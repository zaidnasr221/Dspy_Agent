"""Per-detail output: ARTICLE DATABASE + ASSEMBLY DATABASE for every detail (schema.DetailOutput).

Built deterministically from the committed, verified extraction (no model call):
- articles: every part shown in the detail, with depth / edge_spacing / spacing / quantity /
  material / finish / color and all else found, taken from the detail first and then from linked
  records on other pages (tables, profile sheets), always with the source page;
- system: SG / CC / semi-SG computed from verified glazing retention relationships and
  compared with the model's reading;
- assemblies: only graph-eligible (verified, undisputed) relationships, typed as
  clamped / bonded / fixed / supported / movement / insertion / other, with fastener_assigned only
  for 'fixed'. Everything that cannot be stated with evidence goes to missing_information/unresolved.
"""

import re
from collections import Counter

from pydantic import ValidationError

from facade_dspy.catalogue import articles as article_index
from facade_dspy.catalogue.conflicts import claim_conflict, is_ditto
from facade_dspy.catalogue.lengths import LENGTH_FIELDS, comparison_key, is_repeat_span
from facade_dspy.knowledge.numbers import parse_length
from facade_dspy.knowledge import rules
from facade_dspy.catalogue.catalogue_databases import _article_fields
from facade_dspy.core.storage import objecthash
from facade_dspy.contracts.schema import ArticleRecord, AssemblyRecord, validate_output

FIELDS = ('depth', 'edge_spacing', 'spacing', 'quantity')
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
}
RELATION_BY_PREDICATE = {'clipped_into': 'insertion', 'seals_against': 'other', 'isolates': 'other', 'spaces': 'other'}


def _ref(provenance, kind='detail', text=None, page=None):
    box = (provenance or {}).get('bbox')
    return dict(page=page or provenance['pdf_page'], kind=kind, bbox=box if box and len(box) == 4 else None, text=text)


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


def _pick(facts, occurrence_ids, field=None, page=None, table_first=False):
    """Facts printed for this occurrence first, then the rest; returns (chosen, conflicting values).
    table_first: an article's own fields (depth, material, finish, color...) come from its article table first;
    a drawing that prints another value is a conflict, not the answer."""
    table = [f for f in facts if f.get('source_header')] if table_first else []
    local = [
        f
        for f in facts
        if f not in table
        and (f.get('canonical_subject_id') in occurrence_ids or f.get('occurrence_id') in occurrence_ids)
    ]
    ordered = table + local + [f for f in facts if f not in table and f not in local]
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
        values.setdefault((comparison_key(field, value, unit, fact.get('bound')), fact.get('per')), fact)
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
    if field is None or field in article_index.STANDARD_FIELDS - article_index.INSTALLATION_FIELDS:
        conflict = claim_conflict((fact, page) for fact in usable)
        return chosen, [conflict] if conflict else []
    # An installation or other measured value belongs to a place (rail, rail end, condition, datum): values at
    # different places are each that place's value, not a conflict. A place part that was not read matches
    # any, so a value whose place is not known to differ still conflicts.
    conflicts = []
    for fact in usable:
        here = _installation_place(fact)
        group = [other for other in usable if _same_place(here, _installation_place(other))]
        same = (
            len({(comparison_key(field, o.get('value'), o.get('unit'), o.get('bound')), o.get('per')) for o in group})
            < 2
        )
        conflict = None if same else claim_conflict((other, page) for other in group)  # 150 mm = 15 cm
        if conflict and conflict not in conflicts:
            conflicts.append(conflict)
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
    rail = frozenset(rules.label_words(fact.get('rail')).split())
    end = (fact.get('edge_reference') or {}).get('rail_end')
    return rail, end, rules.label_words(fact.get('condition')), rules.label_words(fact.get('datum'))


def _same_place(left, right):
    """Two places that may be the same: every part read for both is equal (an unread part matches any)."""
    return all(not a or not b or a == b for a, b in zip(left, right))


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
    """offset_applied comes from the one edge_spacing calculation (catalogue_databases._edge_distance, #179)."""
    return _value(
        fact,
        edge_reference=fact.get('edge_reference'),
        rail=fact.get('rail'),
        printed_value=_clean(fact.get('source_value')),
        offset_applied=fact.get('offset_applied'),
    )


def _label(node, used):
    base = node.get('label') or node.get('kind') or 'part'
    label = base if base not in used else f"{base} ({node['id']})"
    used.add(label)
    return label


def _piece_only(item):
    """Step 9: edge_spacing and spacing belong to pieces. A value read for a bar or parameter is kept
    under 'other' (all else found) instead of being dropped, and is not reported as missing."""
    if item.get('article_type') == 'piece':
        return
    for field in rules.PIECE_ONLY_FIELDS:
        value = item.pop(field, None)
        if value:
            item['other'][field] = {k: value.get(k) for k in ('value', 'unit', 'bound', 'condition', 'evidence')}
        if field in item['missing_information']:
            item['missing_information'].remove(field)
    item['missing_information'] = [
        m for m in item['missing_information'] if not m.startswith(('spacing rail', 'edge_spacing reference'))
    ]


def most_specific(roles):
    """Roles without the broader classes that another role of the set refines ('gasket' when
    'gasket_internal' is also read): a more specific reading is not a conflict with its parent class."""
    families = rules.classes()
    return [role for role in roles if not any(families.get(other, {}).get('parent') == role for other in roles)]


def _article(record, nodes, index, used):
    node = nodes[0]
    record = article_index.for_occurrence(record, node, index)
    ids = {n['canonical_id'] for n in nodes}
    printed = _printed_identity(record, node)
    name = _table_role(record)
    read = node.get('profile_role') if node.get('profile_role') in rules.classes() else None
    if name and read and most_specific([name, read]) == [read]:
        name = read  # the page refines the table's broader class (gasket -> gasket_internal)
    # The table decides; a different role read on the page stays visible for review.
    disagreement = [f'profile_role: {name} (table) | {read} (detail)'] if name and read and read != name else []
    if name is None and (printed or rules.family(node) == 'fixation_point'):
        name = rules.family(node)
        if name is None and not rules.ambiguous_class_label(node.get('label')):
            name = rules.family(dict(kind=record.get('profile_role') or ''))
    clarification = None
    if name is None:
        drawn = node.get('kind') or node.get('label')
        clarification = drawn if printed else f'role not printed; drawn part read as {drawn}'
    item = dict(
        profile_id=record.get('profile_id'),
        label=_label(node, used),
        occurrence_id=node['canonical_id'],
        profile_role=name or 'other',
        role_clarification=clarification,
        # The type comes from print or from a printed role's class; a drawn shape alone gives none.
        article_type=(node.get('article_type') if printed else None) or rules.default_article_type(name),
        system=[],
        sources=[],
        conflicts=disagreement,
        other={},
        missing_information=[],
    )
    for field in FIELDS:
        facts = article_index.linked_facts(record, index, field)
        if field in article_index.INSTALLATION_FIELDS:
            facts = [f for f in facts if f.get('canonical_subject_id') in ids or f.get('occurrence_id') in ids]
        if field == 'spacing':
            facts = [fact for fact in facts if not is_repeat_span(fact.get('value'))]
        if field == 'quantity':
            # A stated quantity rule takes precedence over the count seen in a drawing.
            facts = [f for f in facts if 'canonical_subject_id' in f]
        if field in ('edge_spacing', 'spacing'):
            facts = _merge_bounds(facts)
        fact, conflicts = _pick(facts, ids, field, table_first=field not in article_index.INSTALLATION_FIELDS)
        if fact is None:
            item['missing_information'].append(field)
            continue
        item[field] = _edge(fact) if field == 'edge_spacing' else _value(fact)
        if field == 'spacing':
            item[field]['rail'] = fact.get('rail')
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
        item['conflicts'] += [f'{field}: {c}' for c in conflicts]
        if field in article_index.INSTALLATION_FIELDS:
            # 'other' holds plain values: the place and the 'per' are in the name.
            for name, other in _other_places(facts, fact, field).items():
                item['other'][name] = _value(other)
    for field in ('material', 'finish', 'color'):
        facts = [
            dict(value=n[field], provenance=n['provenance'], occurrence_id=n['canonical_id'])
            for n in nodes
            if n.get(field)
        ] + list(record.get(field + '_observations') or [])
        fact, conflicts = _pick(facts, ids, table_first=True)
        if fact is None:
            item['missing_information'].append(field)
        else:
            item[field] = _value(fact)
            item['conflicts'] += [f'{field}: {c}' for c in conflicts]
    for table in record.get('table_observations', []):
        for cell in article_index.property_cells(table):
            header = article_index._field_name(cell['header'])
            if not cell['value'] or is_ditto(cell['value']) or header in item['other']:
                continue
            item['other'][header] = dict(
                value=_clean(cell['value']),
                unit=cell.get('unit'),
                evidence=[_ref(table['provenance'], 'table', cell['header'])],
            )
    for field in article_index.other_fields(record, index):
        facts = article_index.linked_facts(record, index, field)
        fact, conflicts = _pick(facts, ids, field, table_first=True)
        if fact is not None:
            item['other'][field] = _value(fact)
            item['conflicts'] += [f'{field}: {c}' for c in conflicts]
            item['other'].update({name: _value(other) for name, other in _other_places(facts, fact, field).items()})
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
    _printed_spacing_type(item)
    _piece_only(item)
    item['evidence_status'] = 'explicit' if printed else 'visual'
    if not printed:
        item['inference_reason'] = (
            node.get('article_identity_basis') or 'part drawn in the detail without a printed article ID'
        )
    if not printed or not record.get('profile_id'):
        item['missing_information'].append('article id not printed')
    if item['profile_role'] == 'other' and 'profile_role' not in item['missing_information']:
        item['missing_information'].append('profile_role')
    return item


def _printed_spacing_type(item):
    """A part with a printed edge distance or spacing along a rail is a piece: only pieces are placed at
    intervals. This types a part that print does not otherwise type, from printed values, not its shape."""
    spaced = [item.get(field) for field in rules.PIECE_ONLY_FIELDS if item.get(field)]
    if item['article_type'] is None and spaced:
        item['article_type'] = 'piece'
        item['other']['article_type_basis'] = dict(
            value='printed spacing along a rail', evidence=[e for value in spaced for e in value.get('evidence', [])]
        )


def _head_class(text):
    """The class a printed description names (rules.head_class: the head word decides)."""
    return rules.head_class(text)


def _printed_identity(record, node):
    """The part is identified in print: its article ID is printed (not inferred), a table lists it, or its name
    is printed beside it (the reader marks that explicit)."""
    inferred = node.get('article_identity_basis')
    named = node.get('evidence_status') == 'explicit' and not inferred
    return (bool(record.get('profile_id')) and not inferred) or bool(record.get('table_observations')) or named


def _table_role(record):
    """The role printed for the article in its table row (a Description or similar column, see
    knowledge/table_roles.json): the most common class those words name, or None."""
    headers = set(rules.knowledge('table_roles')['description_headers'])
    found = Counter()
    for table in record.get('table_observations', []):
        for cell in table['fields']:
            text = cell.get('value')
            if (
                rules.norm(cell['header']) in headers
                and isinstance(text, str)
                and not rules.ambiguous_class_label(text)
            ):
                role = _head_class(text)
                if role:
                    found[role] += 1
    return found.most_common(1)[0][0] if found else None


def _relation(claim, refs, local_nodes, article_rows, system_type, unresolved, shared_fasteners=()):
    predicate = claim['canonical_predicate']
    relation = claim.get('relation_type') or claim.get('relation') or RELATION_BY_PREDICATE.get(predicate, 'other')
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
            dict(article=refs[node['canonical_id']], role=role, occurrence_id=node['canonical_id'])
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
                type=rules.family(node) or fastener.get('type'),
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
    members = [node for node, _ in participants] + path + ([engages] if engages else [])
    item['system_part'] = rules.retention_system(claim, local_nodes) or rules.system_part_of(members)
    item['_axis'] = rules.axis_of(members)
    return item


def conventional_glazing(detail, nodes, claims, source_text):
    """Use an explicit catalogue heading when a verified pressure-plate fixing shows the mechanism."""
    if detail.get('system_type') != 'CC' or not any(rules.family(node) in {'glass', 'infill'} for node in nodes):
        return None
    page = detail['provenance']['pdf_page']
    heading = next(
        (
            row['text']
            for row in source_text
            if row['provenance']['pdf_page'] == page
            and rules.norm(row['text']) in {'conventional glazing', 'conventional glazing system'}
        ),
        None,
    )
    if not heading:
        return None
    fixing = next(
        (
            claim['evidence']
            for claim in claims
            if claim.get('graph_eligible')
            and claim.get('relation') == 'fixed'
            and claim.get('fastener_assigned')
            and (claim.get('evidence') or '').strip()
            and rules.family(claim['source_component']) == 'pressure_plate'
            and rules.family(claim['target_component']) in {'mullion', 'transom'}
        ),
        None,
    )
    if fixing:
        return dict(type='CC', evidence=[f'PDF page {page}: {heading}', fixing], evidence_status='explicit')
    return None


def _table_outputs(catalogue, records, index):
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
                article_type=None,
                material=None,
                finish=None,
                color=None,
            )
            scoped = dict(
                record,
                occurrences=[node],
                table_observations=[table],
                measurements=[],
                **_article_fields([], [], [table]),
            )
            row = ArticleRecord.model_validate(_article(scoped, [node], index, set())).model_dump()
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
    catalogue, details, entities, article_database, assembly_database, index, references=(), source_text=()
):
    """One validated DetailOutput per source detail, plus the issues found while building them."""
    outputs, issues = [], []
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
        computed, system_problems = rules.system_issues(detail.get('system_type'), nodes, claims)
        if computed['type'] is None:
            explicit = conventional_glazing(detail, nodes, claims, source_text)
            if explicit:
                computed, system_problems = explicit, []
        system_type = computed['type']
        unresolved = [
            f"system: {p['issue']} (declared {p.get('declared')}, computed {p.get('computed')})"
            for p in system_problems
        ]
        used, refs, rows = set(), {}, []
        for record, occurrence in ((r, o) for r, items in by_detail.get(did, {}).values() for o in items):
            try:
                row = ArticleRecord.model_validate(_article(record, [occurrence], index, used)).model_dump()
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
        feeds = rules.view_feeds(detail.get('view_type'))
        for claim in claims:
            if feeds == 'article':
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
        per_axis = None
        if system_type == 'semi-SG':
            # semi-SG: one axis CC, the other SG. Learn each axis's system from relations whose parts
            # identify it, then give the same system part to the other relations on that axis.
            seen = {}
            for item in pending:
                if item['system_part'] and item['_axis']:
                    seen.setdefault(item['_axis'], set()).add(item['system_part'])
            per_axis, axis_problems = rules.semi_axes(seen)
            unresolved += [f'system: {p}' for p in axis_problems]
            issues += [
                dict(category='system_type_check', detail_id=did, issue=p, provenance=detail['provenance'])
                for p in axis_problems
            ]
            for item in pending:
                if not item['system_part'] and item['_axis'] in per_axis:
                    item['system_part'] = per_axis[item['_axis']]
                    item['missing_information'].append(f"system part taken from the {item['_axis']} axis")
        for item in pending:
            item.pop('_axis')
            if system_type == 'semi-SG' and not item['system_part']:
                unresolved.append(f"{item['assembly_id']}: system part (SG or CC) not identifiable in semi-SG detail")
                continue
            try:
                assemblies.append(AssemblyRecord.model_validate(item).model_dump())
            except ValidationError as error:
                unresolved.append(f"{item['assembly_id']}: {error.errors()[0]['msg']}")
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
            position=detail.get('position'),
            system=dict(**computed, declared_type=detail.get('system_type'), per_axis=per_axis or None),
            article_database=rows,
            assembly_database=assemblies,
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
        issues += [
            dict(category='system_type_check', detail_id=did, **p, provenance=detail['provenance'])
            for p in system_problems
        ]
    outputs.extend(_table_outputs(catalogue, article_database, index))
    return outputs, issues


def file_name(output):
    local = re.sub(r'[^A-Za-z0-9]+', '_', output['detail_id'].split(':')[-1])[:40]
    return f"p{output['page']:04}_{local}.json"
