"""Saved readings to facts: each region's reading (proposals/*.json), with its review and relation checks,
projected into the facts the catalogue is built from - details, entities, relations, measurements, tables and
instructions - and the reviewer's questions they raise. Changes when the reading schema changes; the export
(export.py) builds and writes the deliverables from what is collected here.
"""

from cwc_catalogue.output.relationship_status import (
    relationship_status,
    disputed_claims,
    _relationship_evidence_key,
    verified_contacts,
    verified_insertions,
    canonical_id,
    occurrence_keys,
)
from collections import defaultdict
import re
import unicodedata

from cwc_catalogue.postprocess import articles as article_index
from cwc_catalogue.postprocess.lengths import LENGTH_FIELDS
from cwc_catalogue.postprocess.scope import unnumbered_roles
from cwc_catalogue.core.storage import read
from cwc_catalogue.contracts.schema import validate
from cwc_catalogue.knowledge import rules
from cwc_catalogue.knowledge.fields import ARTICLE_FIELDS
from cwc_catalogue.knowledge.numbers import length_units
from cwc_catalogue.output.questions import question

class Scope:
    """Identity scope of the document: IDs and namespaces every record of it uses."""

    def __init__(self, source, identity):
        self.source, self.identity = source, identity
        self.docid = 'pdf:' + source['source_sha256']
        self.brand = identity.get('manufacturer_brand')
        self.system = identity.get('system_id')
        self.brand_key, self.system_key = rules.identity_keys(identity)
        # Case, spacing and legal-form suffixes do not split a brand/system scope.
        self.namespace = (
            (self.brand_key + ':' + self.system_key)
            if self.brand_key and self.system_key
            else self.docid + ':unresolved_identity'
        )
        self.component_scope = (
            ('system', self.brand_key, self.system_key)
            if self.brand_key and self.system_key
            else ('document', self.docid)
        )

class Collected:
    """Records gathered from all committed proposals, in reading order."""

    def __init__(self):
        self.registry = defaultdict(list)
        self.entities = []
        self.details = []
        self.relations = []
        self.measurements = []
        self.tables = []
        self.rows = []
        self.instructions = []
        self.questions = []
        self.transcription = []
        self.records = {}
        self.edge_linked = []

class _Region:
    """One committed region proposal: its validated value and the IDs and provenance of its records."""

    def __init__(self, run, record, scope, value):
        self.record, self.scope, self.value = record, scope, value
        self.unit = record['unit']
        self.uid = self.unit['unit_id']
        self.n = self.unit['pdf_page']
        self.index = read(run / 'index' / f'p{self.n:04}.json')
        self.detail_keys = {d['id']: self.key('detail', d['id']) for d in value['details']}
        self.entity_keys = {node['id']: self.key('entity', node['id']) for node in value['nodes']}
        self.node_map = {v['id']: v for v in value['nodes']}

    def provenance(self, box):
        scope, identity, source = self.scope, self.scope.identity, self.scope.source
        return dict(
            manufacturer_brand=scope.brand,
            system_id=scope.system,
            document_id=scope.docid,
            edition=identity.get('edition'),
            source_sha256=source['source_sha256'],
            pdf_page=self.n,
            printed_page=self.index['printed_page'],
            region_id=self.uid,
            bbox=box,
            source_image=f'images/p{self.n:04}.png',
            reading_method=self.record['metadata'].get('method', 'visual reading'),
            review_status='proposed',
        )

    def scoped(self, local):
        return self.scope.docid + ':' + self.uid + ':' + local

    def key(self, kind, *local):
        return canonical_id(kind, self.scope.docid, self.uid, *local)

def review_checks(run):
    """Relation-check verdicts and source-review findings per region."""
    verdicts = {}
    for path in sorted((run / 'verifications').glob('*.json')):
        check = read(path)
        verdicts[check['unit_id']] = check['verdicts']
    # Review errors dispute only the relationships they name, never the whole region.
    review_errors = {}
    for path in sorted((run / 'reviews').glob('*.json')):
        review = read(path)
        review_errors.setdefault(review['unit_id'], []).extend(review['findings'])
    return verdicts, review_errors

def _printed_roles(value, texts):
    """A part's name (profile_role) is kept only when it is printed: in its own label as read, the
    transcription, the native PDF text or a table cell. A name the reader gave that nothing prints is dropped."""
    cells = [str(c) for t in value['tables'] for row in t['rows'] for c in row['cells'] if c]
    page = ' '.join(' '.join([*texts, *cells]).casefold().split())
    for node in value['nodes']:
        role = ' '.join((node['profile_role'] or '').casefold().split())
        label = ' '.join(node['label'].casefold().split())
        if role and role not in ('other', 'fixation_point') and role not in page and role not in label:
            node['profile_role'] = None

def read_proposal(run, record, units, scope, verdicts, review_errors, found):
    """Add one committed region proposal to the collected records."""
    source = scope.source
    unit = record['unit']
    uid = unit['unit_id']
    n = unit['pdf_page']
    if record.get('metadata', {}).get('source_sha256') != source['source_sha256']:
        raise ValueError('Proposal belongs to a different source PDF')
    if uid not in {u['unit_id'] for u in units}:
        raise ValueError('Proposal belongs to an unknown unit')
    value = validate(record['extraction'], n)
    found.records[uid] = record
    region = _Region(run, record, scope, value)
    _printed_roles(value, [s['text'] for s in record.get('source_text', [])] + [region.index.get('native_text') or ''])
    _add_details(region, found)
    node_status = _add_entities(region, found)
    _add_relations(region, node_status, verdicts, review_errors, found)
    _add_measurements(region, found)
    _add_tables(region, found)
    _add_instructions(region, found)

def _add_details(region, found):
    value, details = region.value, found.details
    scoped, provenance, detail_keys = region.scoped, region.provenance, region.detail_keys
    for d in value['details']:
        details.append(
            dict(
                **d,
                detail_id=scoped(d['id']),
                canonical_id=detail_keys[d['id']],
                record_class='synthetic_review_bucket' if 'review bucket' in d['title'].casefold() else 'source_detail',
                provenance=provenance(d['bbox']),
            )
        )

def _add_entities(region, found):
    """Entities and their article registry; returns the article status of each node whose article ID is
    not a grounded literal (unparsed, ungrounded, or grounding unavailable)."""
    record, value, index = region.record, region.value, region.index
    scoped, provenance, entity_keys, detail_keys = (
        region.scoped,
        region.provenance,
        region.entity_keys,
        region.detail_keys,
    )
    namespace, component_scope = region.scope.namespace, region.scope.component_scope
    registry, questions, entities = found.registry, found.questions, found.entities
    # Grounding: a component article ID must appear in text read from this page (model transcription,
    # native PDF text or table cells). Without any such text the check is unavailable, not failed.
    evidence_texts = [s['text'] for s in record.get('source_text', [])] + [index.get('native_text') or '']
    evidence_texts.extend(
        ref
        for t in value['tables']
        for column in article_index.article_columns(t)
        for row in t['rows']
        for header, cell in zip(t['columns'], row['cells'])
        if cell and header == column
        for ref in rules.table_articles(cell)[0]
    )
    can_ground = any(x.strip() for x in evidence_texts)
    node_status = {}
    for node in value['nodes']:
        kind = node['kind'].casefold()
        article = node['article_id']
        literal = rules.literal_article(article, kind)
        is_grounded = rules.grounded(article, evidence_texts) if literal and can_ground else None
        valid = literal and is_grounded is not False
        article_id_key = rules.article_key(article) if valid else None
        article_status = (
            None
            if not article
            else 'literal_component_article'
            if valid
            else 'ungrounded_article'
            if literal
            else 'drawing_reference'
            if rules.drawing_reference(article)
            else 'unparsed_article_label'
        )
        if article and (not literal or is_grounded is not True):
            node_status[node['id']] = (
                'article_unparsed'
                if not literal
                else 'article_ungrounded'
                if is_grounded is False
                else 'article_grounding_unavailable'
            )
        cls = (
            'drawing_reference'
            if kind == 'drawing_reference'
            else 'connection'
            if kind in ['connection', 'joint', 'assembly_connection']
            else 'machining_feature'
            if not article and any(s in kind for s in ['hole', 'feature', 'machining', 'pattern'])
            else 'unresolved_reference'
            if 'unresolved' in kind
            else 'component_definition_reference'
            if 'definition' in kind or valid and 'reference' in kind
            else 'drawing_instance'
        )
        e = dict(
            **node,
            entity_id=scoped(node['id']),
            entity_class=cls,
            component_id=namespace + ':' + article_id_key if valid else None,
            article_status=article_status,
            article_grounded=is_grounded,
            canonical_id=entity_keys[node['id']],
            canonical_detail_id=detail_keys[node['detail_id']],
            canonical_component_id=canonical_id('component', *component_scope, article_id_key) if valid else None,
            provenance=provenance(node['bbox']),
        )
        entities.append(e)
        if valid:
            registry[article_id_key].append(
                dict(
                    kind=node['kind'],
                    label=node['label'],
                    material=node['material'],
                    literal_article_id=article,
                    canonical_entity_id=e['canonical_id'],
                    provenance=e['provenance'],
                )
            )
        elif article:
            category = 'ungrounded_article' if article_status == 'ungrounded_article' else 'unresolved_article_label'
            questions.append(question(category, article, e['provenance'], article_status=article_status))
    return node_status

def _named(node):
    """The part is named in print (the reader marks that explicit), or is the infill (scope_rules unnumbered_roles)."""
    roles = unnumbered_roles()
    kinds = {rules.norm(node.get('profile_role') or ''), rules.norm(node.get('kind') or '')}
    return node.get('evidence_status') == 'explicit' or bool(kinds & roles)

def _add_relations(region, node_status, verdicts, review_errors, found):
    value, unit, uid = region.value, region.unit, region.uid
    provenance, key, entity_keys, node_map = (
        region.provenance,
        region.key,
        region.entity_keys,
        region.node_map,
    )
    relations, questions = found.relations, found.questions
    checks = verdicts.get(uid, [])
    decisions = rules.relation_verdicts(value['relations'], checks)
    disputed = disputed_claims(review_errors.get(uid, []), value['relations'])
    recovered_relations = verified_contacts(value['relations'], checks, decisions, disputed, unit['bbox'])
    recovered_relations += verified_insertions(value['relations'], checks, decisions, disputed, unit['bbox'], node_map)
    all_relations = value['relations'] + recovered_relations
    relation_keys = occurrence_keys(
        all_relations, lambda r: [r['source'], r['predicate'], r['target'], r['basis'], r['condition']]
    )
    rejected_edges = {
        _relationship_evidence_key(r)
        for i, r in enumerate(value['relations'])
        if rules.claim_id(i) in disputed or decisions.get(rules.claim_id(i)) == 'unsupported'
    }
    seen_edges = set()
    for i, (r, local) in enumerate(zip(all_relations, relation_keys)):
        claim_id = rules.claim_id(i)
        parts = [p['node_id'] for p in r.get('participants') or []] or [r['source'], r['target']]
        numbered = any(
            rules.literal_article(node_map.get(i, {}).get('article_id'), node_map.get(i, {}).get('kind', ''))
            for i in parts
        )
        # A relation with no numbered part (class with class) is published when every part is named in print
        # (or is the infill); it is not sent for verification, so it passes on the static rules alone. Without a
        # verifier, a drawn 'other' or bare 'contacts' between names says too little: only a printed one passes.
        weak = r['basis'] != 'explicit_text' and rules.canonical_predicate(r['predicate']) in ('other', 'contacts')
        named = numbered or (not weak and all(_named(node_map.get(i, {})) for i in parts))
        unchecked = 'missing' if numbered else 'not_checked'
        verdict = 'supported' if i >= len(value['relations']) else decisions.get(claim_id, unchecked)
        rel_status, reasons = relationship_status(
            r,
            node_map[r['source']],
            node_map[r['target']],
            claim_id in disputed,
            scope=unit['bbox'],
            verification=verdict,
            nodes=node_map,
        )
        endpoint_refs = {side: r[side] for side in ('source', 'target')}
        endpoint_refs.update({f'participant_{p["node_id"]}': p['node_id'] for p in r.get('participants') or []})
        endpoint_refs.update(
            {
                f'fixing_{ref}': ref
                for ref in [r.get('fastener_id'), r.get('engages_in'), *(r.get('passes_through') or [])]
                if ref
            }
        )
        for side, ref in endpoint_refs.items():
            # An endpoint whose article ID is not printed on the page may be a hallucinated part.
            if ref in node_status:
                reasons.append(side + '_' + node_status[ref])
                if rel_status in ('proposed', 'disputed'):
                    rel_status = 'unresolved'
        if not named and rel_status == 'proposed':
            rel_status = 'unresolved'
            reasons.append('parts_not_printed')
        predicate = rules.canonical_predicate(r['predicate'])
        if rel_status == 'proposed':
            edge = _relationship_evidence_key(r)
            if edge in rejected_edges:
                rel_status = 'unresolved'
                reasons.append('conflicting_duplicate_relationship')
            elif edge in seen_edges:
                rel_status = 'unresolved'
                reasons.append('duplicate_relationship')
            else:
                seen_edges.add(edge)
        # A relation whose parts are not printed is never published, so it is no question for the reviewer either.
        if rel_status != 'proposed' and named:
            message = f"{r['source']} -{r['predicate']}-> {r['target']}: {rel_status} ({', '.join(reasons)})"
            questions.append(question('relationship_validation', message, provenance(r['bbox'])))
        relations.append(
            dict(
                **r,
                claim_id=claim_id,
                canonical_predicate=predicate,
                verification=verdict,
                relationship_status=rel_status,
                status_reasons=reasons,
                graph_eligible=rel_status == 'proposed',
                human_confirmed=False,
                canonical_id=key('relationship', *local),
                canonical_source_id=entity_keys[r['source']],
                canonical_target_id=entity_keys[r['target']],
                canonical_fastener_id=entity_keys.get(r.get('fastener_id')),
                provenance=provenance(r['bbox']),
            )
        )

def _unit(text):
    """The unit as printed, without the brackets a header prints it in ('(mm)') or a note on where it is printed
    ('mm (as printed in header)'); None when there is none."""
    unit = re.sub(r'\s*\([^()]*\bprinted\b[^()]*\)$', '', (text or '').strip())
    bracketed = re.fullmatch(r'[(\[]\s*([^()\[\]]+?)\s*[)\]]', unit)
    unit = bracketed[1] if bracketed else unit
    return None if unit in ('', 'unknown', 'none') else unit

def _add_measurements(region, found):
    value = region.value
    provenance, key, entity_keys, detail_keys, node_map = (
        region.provenance,
        region.key,
        region.entity_keys,
        region.detail_keys,
        region.node_map,
    )
    measurements = found.measurements
    all_measurements = value['measurements']  # printed values only: nothing is measured from the drawing
    measurement_keys = occurrence_keys(
        all_measurements, lambda m: [m['subject'], m['property'], m['value'], m['unit'], m['datum'], m['condition']]
    )
    for m, local in zip(all_measurements, measurement_keys):
        item = dict(m, unit=_unit(m['unit']))
        # A local ID shared by a part and a detail names the part (node first).
        subject = m['subject']
        subject_id = entity_keys[subject] if subject in entity_keys else detail_keys[subject]
        denominator = node_map.get(m.get('per_node_id'))
        if (
            denominator is not None
            and subject in node_map
            and denominator['detail_id'] == node_map[subject]['detail_id']
        ):
            item.update(
                per_article=denominator['article_id'] or denominator['label'],
                per_occurrence_id=entity_keys[denominator['id']],
            )
        if m.get('between'):  # an angle between two parts of its detail
            item['canonical_between'] = [entity_keys[ref] for ref in m['between']]
        origin = provenance(m['bbox'])
        measurements.append(
            dict(**item, canonical_id=key('measurement', *local), canonical_subject_id=subject_id, provenance=origin)
        )

def _page_text(record, index):
    """What the page prints, as one text: the reader's transcription and the native PDF text."""
    return rules.norm(' '.join([s['text'] for s in record.get('source_text', [])] + [index.get('native_text') or '']))

def _own_columns(columns, id_columns, i):
    """The columns of the article in column i, as (start, end): the whole row, or its own block of a table printed
    in blocks side by side with the same headers ('Article | Length | Article | Length')."""
    names = [rules.norm(column) for column in columns]
    for size in range(2, len(names) // 2 + 1):
        block = names[:size]
        if len(names) % size == 0 and names == block * (len(names) // size) and id_columns & set(columns[:size]):
            return i // size * size, i // size * size + size
    return 0, len(names)

def _add_tables(region, found):
    value, scoped, provenance, key = region.value, region.scoped, region.provenance, region.key
    tables, rows, registry, questions = found.tables, found.rows, found.registry, found.questions
    asked = {  # a part's number that is no article number has its question already (_add_entities)
        rules.article_key(q['message'])
        for q in questions
        if q['category'] == 'unresolved_article_label' and q['provenance']['pdf_page'] == region.n
    }
    page = _page_text(region.record, region.index)
    for t in value['tables']:
        table_key = key('table', t['id'])
        tables.append(
            dict(
                id=t['id'],
                canonical_id=table_key,
                title=t['title'],
                columns=t['columns'],
                units=t['units'],
                footnotes=t['footnotes'],
                provenance=provenance(t['bbox']),
            )
        )
        id_columns = article_index.article_columns(t)
        names = {col: article_index.part_column(col, page, t) for col in id_columns}
        units = [_unit(u) for u in t['units']]
        for i, row in enumerate(t['rows'], 1):
            rows.append(
                dict(
                    table_id=scoped(t['id']),
                    row_number=i,
                    title=t['title'],
                    headers=t['columns'],
                    units=units,
                    canonical_id=key('table_row', t['id'], i),
                    canonical_table_id=table_key,
                    original_table_id=t['id'],
                    cells=row['cells'],
                    footnotes=t['footnotes'],
                    provenance=provenance(row['bbox']),
                )
            )
            for position, (col, cell) in enumerate(zip(t['columns'], row['cells'])):
                if cell and col in id_columns:
                    start, end = _own_columns(t['columns'], id_columns, position)
                    ids, drawing_refs, leftover = rules.table_articles(cell)
                    for ref in ids:
                        registry[rules.article_key(ref)].append(
                            dict(
                                kind='table_reference',
                                label=' | '.join(c or 'Unknown' for c in row['cells'][start:end]),
                                material=None,
                                literal_article_id=ref,
                                column_name=names[col],
                                title=t['title'],  # a table's title is the condition of its rows
                                headers=t['columns'][start:end],
                                units=units[start:end],
                                cells=row['cells'][start:end],
                                footnotes=t['footnotes'],
                                provenance=provenance(row['bbox']),
                            )
                        )
                    for ref in drawing_refs:
                        where = provenance(row['bbox'])
                        questions.append(question('drawing_reference_in_article_column', f'{col}: {ref}', where))
                    if leftover and rules.article_key(leftover) not in asked:
                        where = provenance(row['bbox'])
                        questions.append(question('unparsed_table_article_cell', f'{col}: {leftover}', where))

def _add_instructions(region, found):
    record, value, unit = region.record, region.value, region.unit
    provenance, key, detail_keys = region.provenance, region.key, region.detail_keys
    instructions, questions, transcription = found.instructions, found.questions, found.transcription
    instruction_keys = occurrence_keys(
        value['instructions'], lambda x: [x['detail_id'], x['sequence'], x['text'], x['condition']]
    )
    instructions.extend(
        dict(
            **instruction,
            canonical_id=key('instruction', *local),
            canonical_detail_id=detail_keys[instruction['detail_id']],
            provenance=provenance(instruction['bbox']),
        )
        for instruction, local in zip(value['instructions'], instruction_keys)
    )
    questions.extend(question('source_or_model_question', q, provenance(unit['bbox'])) for q in value['unresolved'])
    transcription.extend(dict(**s, provenance=provenance(s['bbox'])) for s in record.get('source_text', []))

def separate_columns(registry):
    """Two columns of one table told apart only by letter case, with different units ('A' in cm2, 'a' in mm), are two
    properties, and a field's name has no letter case: wherever the catalogue prints them, their headers carry
    the unit they are published in ('A (cm2)', a length 'a (mm)'). A main field or a size of the article keeps its
    name."""
    rows = [o for observations in registry.values() for o in observations if o['kind'] == 'table_reference']
    told_by_case = set()
    for row in rows:
        printed = defaultdict(dict)
        for header, unit in zip(row['headers'], row['units']):
            printed[rules.norm(header)][header] = unit
        told_by_case |= {name for name, units in printed.items() if len(set(units.values())) > 1}
    told_by_case = {n for n in told_by_case if article_index.field_name(n) not in {*ARTICLE_FIELDS, *LENGTH_FIELDS}}

    def named(header, unit):
        if not unit or rules.norm(header) not in told_by_case:
            return header
        unit = 'mm' if unit.lower() in length_units() else unicodedata.normalize('NFKC', unit)
        return f'{header} ({unit})'

    for row in rows:
        row['headers'] = [named(header, unit) for header, unit in zip(row['headers'], row['units'])]

def system_names(rows, registry):
    """A name a 'System' column lists ('AB 50') is a system, and no article in the other tables that print it as a
    heading in their article column; a part drawn with that number is one all the same."""
    for row in rows:
        for header, cell in zip(row['headers'], row['cells']):
            key = rules.article_key(cell) if cell and rules.norm(header) in ('system', 'systems') else None
            if all(o['kind'] == 'table_reference' for o in registry.get(key, ())):
                registry.pop(key, None)

def components(registry, scope):
    namespace, component_scope, brand, system = scope.namespace, scope.component_scope, scope.brand, scope.system
    return [
        dict(
            component_id=namespace + ':' + a,
            canonical_id=canonical_id('component', *component_scope, a),
            article_id=a,
            manufacturer_brand=brand,
            system_id=system,
            observations=obs,
            review_status='proposed',
        )
        for a, obs in sorted(registry.items())
    ]
