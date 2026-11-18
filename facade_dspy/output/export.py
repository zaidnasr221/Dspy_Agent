"""Source-scoped analytical exports and an offline searchable HTML review."""

from facade_dspy.output.article_table import (
    link_edge_offsets,
    offset_direction_questions,
    build_article_table,
    article_table_review_questions,
    article_table_summary,
    article_table_value_questions,
)
from facade_dspy.output.files import write_report, table, dataset
from facade_dspy.output.relationship_status import (
    literal_article,
    relationship_status,
    disputed_claims,
    _relationship_evidence_key,
    verified_contacts,
    verified_insertions,
    canonical_id,
    occurrence_keys,
)
from facade_dspy.output.corrections import (
    _reviewed_corrections,
    reviewed_mirror_article,
    apply_reviewed_dimensions,
)
from collections import defaultdict
from pathlib import Path
import html
import json

import pymupdf
from facade_dspy.catalogue.catalogue_databases import build_databases
from facade_dspy.document.dimension_geometry import recover_depths
from facade_dspy.catalogue import articles as article_index
from facade_dspy.catalogue import assembly as detail_assembly
from facade_dspy.document import references as cross_references
from facade_dspy.catalogue import deliverables
from facade_dspy.catalogue.conflicts import is_ditto
from facade_dspy.core.storage import read, dump, objecthash
from facade_dspy.contracts.schema import validate
from facade_dspy.core.storage import published_directory, result_path
from facade_dspy.contracts.schema import Identity
import shutil
from facade_dspy.knowledge import rules


# What a reader of the results needs: the two deliverables and the open questions. Everything else
# is intermediate data (kept for replay, audits and the analysis tools) under data/internal/.


def tidy_questions(questions):
    """Open questions only: boilerplate model notes go to data/internal/model_notes.json,
    identical questions (all fields equal) on the same page are listed once, ordered by page then category."""
    from facade_dspy.catalogue.scope import boilerplate

    notes, kept, seen = [], [], set()
    for q in questions:
        if q.get('category') == 'source_or_model_question' and boilerplate(q.get('message')):
            notes.append(q)
            continue
        page = (q.get('provenance') or {}).get('pdf_page') if isinstance(q.get('provenance'), dict) else None
        # Every field but the provenance tells questions apart: many share one message and name their
        # article, rail or field in other keys, and must not be merged into one.
        fields = json.dumps({k: v for k, v in q.items() if k != 'provenance'}, sort_keys=True, default=str)
        key = (fields, page)
        if key in seen:
            continue
        seen.add(key)
        kept.append(q)

    def order(q):
        page = (q.get('provenance') or {}).get('pdf_page') if isinstance(q.get('provenance'), dict) else None
        return (page if isinstance(page, int) else 10**9, str(q.get('category')))

    return sorted(kept, key=order), notes


class _Scope:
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


class _Collected:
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
        self.crop_plans = []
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
            reading_method=self.record['metadata'].get('method', 'Claude Code visual reading'),
            review_status='proposed',
        )

    def scoped(self, local):
        return self.scope.docid + ':' + self.uid + ':' + local

    def key(self, kind, *local):
        return canonical_id(kind, self.scope.docid, self.uid, *local)


def _review_checks(run):
    """Relation-check verdicts and source-review findings per region."""
    verdicts = {}
    for path in (run / 'verifications').glob('*.json'):
        check = read(path)
        verdicts[check['unit_id']] = check['verdicts']
    # Review errors dispute only the relationships they name, never the whole region.
    review_errors = {}
    for path in (run / 'reviews').glob('*.json'):
        review = read(path)
        review_errors.setdefault(review['unit_id'], []).extend(review['findings'])
    return verdicts, review_errors


def _read_proposal(run, record, units, scope, verdicts, review_errors, found):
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
    mirror = reviewed_mirror_article(source['source_sha256'], n, value['nodes'])
    if mirror:
        node = next(node for node in value['nodes'] if node['id'] == mirror)
        node.update(_reviewed_corrections(source['source_sha256'])['mirror']['update'])
    region = _Region(run, record, scope, value)
    _add_details(region, found)
    node_status = _add_entities(region, mirror, found)
    _add_relations(region, node_status, verdicts, review_errors, found)
    _add_measurements(run, region, found)
    _add_tables(region, found)
    _add_instructions_and_crops(run, region, found)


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


def _add_entities(region, mirror, found):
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
        for row in t['rows']
        for header, cell in zip(t['columns'], row['cells'])
        if cell and article_index.article_column(header, t['columns'])
        for ref in rules.table_articles(cell)[0]
    )
    can_ground = any(x.strip() for x in evidence_texts)
    node_status = {}
    for node in value['nodes']:
        kind = node['kind'].casefold()
        article = node['article_id']
        literal = literal_article(article, kind)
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
        category = (
            'tool'
            if any(s in kind for s in ['tool', 'jig'])
            else 'consumable'
            if any(s in kind for s in ['consumable', 'sealant', 'adhesive'])
            else 'fastener'
            if any(s in kind for s in ['screw', 'bolt', 'fastener'])
            else 'profile'
            if any(s in kind for s in ['mullion', 'transom', 'profile'])
            else 'unknown'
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
            component_category=category,
            component_id=namespace + ':' + article_id_key if valid else None,
            article_status=article_status,
            article_grounded=is_grounded,
            canonical_id=entity_keys[node['id']],
            canonical_detail_id=detail_keys[node['detail_id']],
            canonical_component_id=canonical_id('component', *component_scope, article_id_key) if valid else None,
            quantity_scope='observed illustration occurrence, not required installed quantity',
            provenance=provenance(node['bbox']),
        )
        if node['id'] == mirror:
            e['article_identity_basis'] = node['inference_reason']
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
            questions.append(
                dict(
                    category='ungrounded_article'
                    if article_status == 'ungrounded_article'
                    else 'unresolved_article_label',
                    message=article,
                    article_status=article_status,
                    provenance=e['provenance'],
                )
            )
    return node_status


def _add_relations(region, node_status, verdicts, review_errors, found):
    record, value, unit, uid = region.record, region.value, region.unit, region.uid
    scoped, provenance, key, entity_keys, node_map = (
        region.scoped,
        region.provenance,
        region.key,
        region.entity_keys,
        region.node_map,
    )
    relations, questions = found.relations, found.questions
    checks = verdicts.get(uid, [])
    decisions = rules.relation_verdicts(value['relations'], checks)
    disputed = disputed_claims(review_errors.get(uid, []), value['relations'], node_map)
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
        verdict = 'supported' if i >= len(value['relations']) else decisions.get(claim_id, 'missing')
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
        if (
            record['metadata'].get('legacy_review_unavailable')
            or record['metadata'].get('method') == 'reuse_exact_source_hash; no model call'
        ):
            reasons.append('legacy_review_unavailable')
            if rel_status == 'proposed':
                rel_status = 'unresolved'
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
        if rel_status != 'proposed':
            questions.append(
                dict(
                    category='relationship_validation',
                    message=f"{r['source']} -{r['predicate']}-> {r['target']}: {rel_status} ({', '.join(reasons)})",
                    provenance=provenance(r['bbox']),
                )
            )
        relations.append(
            dict(
                **r,
                source_node=scoped(r['source']),
                target_node=scoped(r['target']),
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
                source_article_id=node_map[r['source']]['article_id'],
                target_article_id=node_map[r['target']]['article_id'],
                provenance=provenance(r['bbox']),
            )
        )


def _add_measurements(run, region, found):
    record, value, n = region.record, region.value, region.n
    provenance, key, entity_keys, detail_keys, node_map = (
        region.provenance,
        region.key,
        region.entity_keys,
        region.detail_keys,
        region.node_map,
    )
    measurements = found.measurements
    recovered = []
    if record.get('source_text') and any(m['subject'] in detail_keys for m in value['measurements']):
        with pymupdf.open(run / 'source.pdf') as pdf:
            recovered = recover_depths(value, record['source_text'], pdf[n - 1])
    all_measurements = value['measurements'] + recovered
    measurement_keys = occurrence_keys(
        all_measurements, lambda m: [m['subject'], m['property'], m['value'], m['unit'], m['datum'], m['condition']]
    )
    for i, (m, local) in enumerate(zip(all_measurements, measurement_keys)):
        item = dict(m)
        if item['unit'] in ['', 'unknown', '(none)']:
            item['unit'] = None
        # Match the legacy full-page merge's node-first resolution of shared local IDs.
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
        origin = provenance(m['bbox'])
        if i >= len(value['measurements']):
            origin['reading_method'] = 'PDF dimension bar and profile contour alignment'
        measurements.append(
            dict(**item, canonical_id=key('measurement', *local), canonical_subject_id=subject_id, provenance=origin)
        )


def _add_tables(region, found):
    value, scoped, provenance, key = region.value, region.scoped, region.provenance, region.key
    tables, rows, registry, questions = found.tables, found.rows, found.registry, found.questions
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
        for i, row in enumerate(t['rows'], 1):
            rows.append(
                dict(
                    table_id=scoped(t['id']),
                    row_number=i,
                    title=t['title'],
                    headers=t['columns'],
                    units=[None if u in ['', 'unknown', '(none)'] else u for u in t['units']],
                    canonical_id=key('table_row', t['id'], i),
                    canonical_table_id=table_key,
                    original_table_id=t['id'],
                    cells=row['cells'],
                    footnotes=t['footnotes'],
                    provenance=provenance(row['bbox']),
                )
            )
            for col, cell in zip(t['columns'], row['cells']):
                if cell and article_index.article_column(col, t['columns']):
                    found, drawing_refs, leftover = rules.table_articles(cell)
                    for ref in found:
                        registry[rules.article_key(ref)].append(
                            dict(
                                kind='table_reference',
                                label=' | '.join(c or 'Unknown' for c in row['cells']),
                                material=None,
                                literal_article_id=ref,
                                headers=t['columns'],
                                units=t['units'],
                                cells=row['cells'],
                                footnotes=t['footnotes'],
                                provenance=provenance(row['bbox']),
                            )
                        )
                    for ref in drawing_refs:
                        questions.append(
                            dict(
                                category='drawing_reference_in_article_column',
                                message=f'{col}: {ref}',
                                provenance=provenance(row['bbox']),
                            )
                        )
                    if leftover:
                        questions.append(
                            dict(
                                category='unparsed_table_article_cell',
                                message=f'{col}: {leftover}',
                                provenance=provenance(row['bbox']),
                            )
                        )


def _add_instructions_and_crops(run, region, found):
    record, value, unit, uid, n = region.record, region.value, region.unit, region.uid, region.n
    provenance, key, detail_keys = region.provenance, region.key, region.detail_keys
    instructions, questions, transcription, crop_plans = (
        found.instructions,
        found.questions,
        found.transcription,
        found.crop_plans,
    )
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
    questions.extend(
        dict(category='source_or_model_question', message=q, provenance=provenance(unit['bbox']))
        for q in value['unresolved']
    )
    transcription.extend(dict(**s, provenance=provenance(s['bbox'])) for s in record.get('source_text', []))
    for i, item in enumerate(value['tables'] + value['details']):
        box = item['bbox']
        target = run / 'crops' / (objecthash(uid + str(i))[:24] + '.png')
        target.parent.mkdir(exist_ok=True)
        if box[2] > box[0] and box[3] > box[1]:
            crop_plans.append(
                dict(target=target, pdf_page=n, bbox=box, title=item['title'], provenance=provenance(box))
            )


def _render_crops(run, crop_plans):
    crops = []
    with pymupdf.open(run / 'source.pdf') as pdf:
        for plan in crop_plans:
            page = pdf[plan['pdf_page'] - 1]
            w, h = page.rect.width, page.rect.height
            box = plan['bbox']
            clip = pymupdf.Rect(box[0] * w, box[1] * h, box[2] * w, box[3] * h)
            scale = 1800 / max(clip.width, clip.height)
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False).save(plan['target'])
            crops.append(dict(title=plan['title'], image='crops/' + plan['target'].name, provenance=plan['provenance']))
    return crops


def _components(registry, scope):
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


def _material_conflicts(components):
    conflicts = []
    for c in components:
        materials = sorted(
            {
                o['material'].casefold().strip()
                for o in c['observations']
                if o.get('material') and not is_ditto(o['material'])
            }
        )
        if len(materials) > 1:
            conflicts.append(
                dict(
                    article_id=c['article_id'],
                    property='material',
                    claims=materials,
                    evidence=c['observations'],
                    status='potential_conflict_or_variant; source review required',
                )
            )
    return conflicts


def _compare_documents(compare, components, scope, questions):
    """Literal-article links and claim comparisons with other documents of the same manufacturer/system."""
    brand_key, system_key = scope.brand_key, scope.system_key
    cross = []
    comparisons = []
    for directory in compare:
        base = Path(directory)
        if (base / 'outputs/document.json').exists():
            base = base / 'outputs'
        base = published_directory(base)
        doc = read(base / 'document.json')
        oldpath = base / 'components.json'
        if not oldpath.exists():
            oldpath = base / 'full/component_registry_reviewed.json'
        old = read(oldpath)
        old = old.get('components', []) if isinstance(old, dict) else old
        first = old[0] if old else {}
        other_brand = doc.get('manufacturer_brand') or first.get('manufacturer_brand')
        other_system = doc.get('system_id') or first.get('system_id')
        other = rules.identity_keys(dict(manufacturer_brand=other_brand, system_id=other_system))
        if not brand_key or not system_key or None in other or (brand_key, system_key) != other:
            questions.append(
                dict(
                    category='cross_document_scope',
                    message='Manufacturer/system identity does not match or is unknown; no compatibility or component identity links created.',
                    source_document=str(directory),
                )
            )
            continue
        by_id = {rules.article_key(c['article_id']): c for c in old if c.get('article_id')}
        for c in components:
            if c['article_id'] in by_id:
                previous = by_id[c['article_id']]
                cross.append(
                    dict(
                        article_id=c['article_id'],
                        relationship='same_literal_article_reference_within_manufacturer_system',
                        old_document=doc,
                        old_observations=previous,
                        new_observations=c['observations'],
                        compatibility=None,
                        assessment='identity candidate; editions, conditions and conflicting claims retained',
                        review_status='proposed',
                    )
                )
                old_obs = previous.get('observations', [])
                before = {o['material'].strip().casefold() for o in old_obs if o.get('material')}
                after = {o['material'].strip().casefold() for o in c['observations'] if o.get('material')}
                assessment = (
                    'agreement' if before and before == after else 'conflict' if before and after else 'unknown'
                )
                evidence = dict(old_document=doc, old_observations=old_obs, new_observations=c['observations'])
                comparisons.append(
                    dict(
                        article_id=c['article_id'],
                        property_relationship='material',
                        old_claim=sorted(before) or None,
                        new_evidence=sorted(after) or None,
                        source_pages_regions=evidence,
                        assessment=assessment,
                        condition='Different strings may reflect variants or editions; both claims remain proposed. No compatibility inferred.',
                        review_status='requires_source_and_scope_review',
                    )
                )
                comparisons.append(
                    dict(
                        article_id=c['article_id'],
                        property_relationship='description / geometry / relationship applicability',
                        old_claim=[o.get('label') for o in old_obs],
                        new_evidence=[o['label'] for o in c['observations']],
                        source_pages_regions=evidence,
                        assessment='unknown',
                        condition='Compare original tables, units, conditions and drawings; literal identity does not prove these properties equivalent.',
                        review_status='requires_source_and_scope_review',
                    )
                )
    return cross, comparisons


def _review_findings(run, questions):
    for path in (run / 'reviews').glob('*.json'):
        review = read(path)
        for finding in review['findings']:
            questions.append(
                dict(
                    category='model_source_check',
                    unit_id=review['unit_id'],
                    **finding,
                    status='unresolved; not human approval',
                )
            )


def _apply_catalogue_unit(run, measurements):
    """A length printed without a unit - a length field or an offset printed on its own - takes the catalogue's
    base unit, read from the first pages' native or OCR text ("all dimensions in mm"), else mm (#179). The
    measurement is marked unit_source='catalogue' so it never reads as printed; the unit and its page are
    recorded in data/internal/catalogue_unit.json."""
    from facade_dspy.catalogue.lengths import LENGTH_FIELDS
    from facade_dspy.catalogue.edge_spacing import catalogue_unit
    from facade_dspy.knowledge.numbers import parse_length
    from facade_dspy.knowledge.rules import knowledge
    from facade_dspy.output.article_table import _is_offset_fact

    pages = knowledge('catalogue_unit')['pages']
    texts = {}
    for number in range(1, pages + 1):
        # Native text, and the search OCR of a scanned page when it was made.
        parts = [
            read(path).get(key) or ''
            for path, key in (
                (run / 'index' / f'p{number:04}.json', 'native_text'),
                (run / 'search_ocr_v1' / f'p{number:04}.json', 'text'),
            )
            if path.exists()
        ]
        if parts:
            texts[number] = '\n'.join(parts)
    unit, page = catalogue_unit(texts)
    filled = 0
    for measurement in measurements:
        value = measurement.get('value')
        # Only printed numbers take the unit; a symbol such as 'd' stays as printed.
        numeric = all(parse_length(v, unit) is not None for v in (value if isinstance(value, list) else [value]))
        length = article_index._field_name(measurement['property']) in LENGTH_FIELDS or _is_offset_fact(measurement)
        if numeric and length and not (measurement.get('unit') or '').strip():
            measurement.update(unit=unit, unit_source='catalogue')
            filled += 1
    dump(run / 'data/internal/catalogue_unit.json', dict(unit=unit, pdf_page=page, filled_measurements=filled))


def _abs_corrected_edges(article_database):
    """A negative end-to-centre result took its absolute value (#179): the reading needs review."""
    for article in article_database:
        for fact in article.get('edge_spacing') or []:
            if fact.get('calculation_status') == 'end_to_centre_abs':
                reference = fact.get('edge_reference') or {}
                yield dict(
                    category='edge_spacing_abs_corrected',
                    message=(
                        f"negative end-to-centre result made positive: printed {fact.get('source_value')} "
                        f"{fact.get('source_unit') or ''}, offset {reference.get('offset')} "
                        f"{reference.get('offset_unit') or ''} -> {fact['value']} mm; check the reading"
                    ),
                    profile_id=article.get('profile_id'),
                    provenance=fact.get('provenance') or dict(pdf_page=None),
                )


def _catalogue_outputs(run, scope, found):
    """Catalogue-wide article index, cross-page links, explicit references and per-detail outputs; their
    issues become questions."""
    identity, source, docid = scope.identity, scope.source, scope.docid
    components = found.components
    entities, details, measurements, relations, instructions = (
        found.entities,
        found.details,
        found.measurements,
        found.relations,
        found.instructions,
    )
    questions, transcription = found.questions, found.transcription
    apply_reviewed_dimensions(source['source_sha256'], measurements, entities)
    _apply_catalogue_unit(run, measurements)
    # Separately printed offsets are linked once, so article_db and the article table use the same offset.
    found.edge_linked = link_edge_offsets(
        measurements, {n['canonical_id']: n.get('canonical_component_id') or n['canonical_id'] for n in entities}
    )
    article_database, assembly_database = build_databases(
        components, entities, details, found.edge_linked, relations, instructions
    )
    questions.extend(_abs_corrected_edges(article_database))
    index = article_index.build_index(article_database)
    article_database, link_issues = article_index.link(article_database, index)
    reference_links = cross_references.find(
        details, instructions, questions, transcription, relations, measurements, read(run / 'reference_index.json')
    )
    outputs, output_issues = detail_assembly.detail_outputs(
        identity.get('document_name') or source.get('file_name') or docid,
        details,
        entities,
        article_database,
        assembly_database,
        index,
        reference_links,
        transcription,
    )
    questions.extend(
        dict(
            category=i['category'],
            message=json.dumps({k: v for k, v in i.items() if k not in ('category', 'provenance')}, ensure_ascii=False),
            provenance=i.get('provenance') or dict(pdf_page=(i.get('pages') or [None])[0]),
        )
        for i in link_issues + output_issues
    )
    questions.extend(
        dict(category='unresolved_reference', message=r['quote'], provenance=r['provenance'])
        for r in reference_links
        if r['status'] == 'unresolved'
    )
    questions.extend(
        dict(
            category='assembly_missing_information',
            message=message,
            provenance=dict(pdf_page=item['page']),
            assembly_id=item['assembly_id'],
        )
        for output in outputs
        for item in output['assembly_database']
        for message in item.get('missing_information', [])
    )
    return article_database, assembly_database, index, reference_links, outputs


def _more_questions(found, outputs, conflicts):
    """Material conflicts, article-table review questions and unresolved ditto marks."""
    questions, records, measurements, rows = found.questions, found.records, found.measurements, found.rows
    # Material conflicts are review questions, not a separate file.
    questions.extend(
        dict(
            category='material_conflict',
            message=f"{c['article_id']}: {', '.join(c['claims'])}",
            provenance=c['evidence'][0]['provenance'],
        )
        for c in conflicts
    )
    piece_layout_pages = {
        record['extraction']['pdf_page']
        for record in records.values()
        if record['extraction']['page_kind'] == 'piece_layout'
    }
    questions.extend(article_table_review_questions(outputs, measurements, piece_layout_pages))
    for row in rows:
        for field, value in zip(row['headers'], row['cells']):
            if is_ditto(value):
                questions.append(
                    dict(
                        category='unresolved_ditto',
                        message='Ditto mark needs a source value',
                        field=field,
                        mark=value,
                        provenance=row['provenance'],
                    )
                )
    for fact in measurements:
        if is_ditto(fact.get('value')):
            questions.append(
                dict(
                    category='unresolved_ditto',
                    message='Ditto mark needs a source value',
                    field=fact['property'],
                    mark=fact['value'],
                    provenance=fact['provenance'],
                )
            )


def _write_data(run, scope, found, compare, cross, comparisons, catalogue):
    """Datasets, the two deliverables, the article table and the open questions. Returns the questions."""
    identity, source, docid = scope.identity, scope.source, scope.docid
    article_database, assembly_database, index, reference_links, outputs = catalogue
    questions, measurements, relations, transcription = (
        found.questions,
        found.measurements,
        found.relations,
        found.transcription,
    )
    # Only what the output and its review need. Entity sub-lists (drawing instances, tools ...), the
    # transcription, crop list and page index are already inside entities/proposals/the run folder.
    collections = dict(
        components=found.components,
        entities=found.entities,
        details=found.details,
        relationships=relations,
        graph_relationships=[r for r in relations if r['graph_eligible']],
        measurements=measurements,
        tables=found.tables,
        table_rows=found.rows,
        instructions=found.instructions,
    )
    if compare:
        collections.update(cross_document_links=cross, cross_document_comparison=comparisons)
    for name, data in collections.items():
        dataset(run, name, data)
    dump(run / 'data/internal/article_database.json', article_database)
    dump(run / 'data/internal/article_index.json', index)
    dump(run / 'data/internal/reference_links.json', reference_links)
    dump(run / 'data/internal/detail_outputs.json', outputs)
    # Final deliverables of the classification process (catalogue-wide ARTICLE DB and ASSEMBLY DB).
    catalogue_name = identity.get('document_name') or source.get('file_name') or docid
    try:
        article_db, assembly_db = deliverables.build(catalogue_name, outputs)
    except ValueError as error:
        article_db, assembly_db = (
            dict(catalogue=catalogue_name, articles=[]),
            dict(catalogue=catalogue_name, assemblies=[]),
        )
        questions.append(dict(category='deliverable_invalid', message=str(error)[:500], provenance=dict(pdf_page=None)))
    dump(run / 'data/article_db.json', article_db)
    questions.extend(deliverables.numbered_role_questions(article_db))
    outside = deliverables.out_of_scope_ids(outputs)
    in_scope = [m for m in found.edge_linked if m.get('canonical_subject_id') not in outside]
    table_data = build_article_table(article_db, in_scope, reference_links, transcription)
    questions.extend(article_table_value_questions(table_data))
    labels = {n['canonical_id']: n.get('article_id') for n in found.entities if n.get('article_id')}
    questions.extend(offset_direction_questions(in_scope, labels))
    questions, model_notes = tidy_questions(questions)
    dump(run / 'data/internal/model_notes.json', model_notes)
    dataset(run, 'questions', questions)
    dump(run / 'data/article_table.json', table_data)
    (run / 'article_table_summary.md').write_text(article_table_summary(table_data), encoding='utf-8')
    dump(run / 'data/assembly_db.json', assembly_db)
    dump(run / 'data/review.json', deliverables.review_view(article_db, assembly_db))
    for output in outputs:
        dump(run / 'data/internal/details' / detail_assembly.file_name(output), output)
    dump(run / 'data/internal/assembly_database.json', assembly_database)
    return questions


def _coverage(run, units, records, source, status):
    """Coverage of the run, the complete and metadata-only pages, and the leaf regions."""
    parents = {u['parent'] for u in units if u['parent']}
    leaves = [u for u in units if u['unit_id'] not in parents]
    complete = [
        n
        for n in range(1, source['page_count'] + 1)
        if all(u['unit_id'] in records for u in leaves if u['pdf_page'] == n)
        and any(u['pdf_page'] == n for u in leaves)
    ]
    metadata_pages = {
        n
        for n in complete
        if all(
            records[u['unit_id']]['extraction']['page_kind'] == 'metadata_index_only'
            for u in leaves
            if u['pdf_page'] == n
        )
    }
    coverage = dict(
        status=status,
        total_pdf_pages=source['page_count'],
        indexed_pages=len(read(run / 'reference_index.json')),
        complete_proposal_pages=complete,
        metadata_pages=sorted(metadata_pages),
        remaining_pages=sorted(set(range(1, source['page_count'] + 1)) - set(complete)),
        completed_region_proposals=len(records),
        total_leaf_regions=len(leaves),
        human_engineering_approved_records=0,
        limitations=[
            'Native text and region detection are retrieval aids.',
            'Source boxes are approximate, not CAD geometry.',
            'Model source checks are not human approval.',
            'Material-string differences do not exhaust compatibility/geometry conflicts.',
        ],
    )
    if (run / 'catalogue_scope.json').is_file():
        scope = read(run / 'catalogue_scope.json')
        coverage['target_pages'] = scope['target_pages']
        coverage['remaining_target_pages'] = sorted(set(scope['target_pages']) - set(complete))
        coverage['support_pages'] = scope['support']
    return coverage, complete, metadata_pages, leaves


def _write_full_pages(run, scope, records, complete, metadata_pages, leaves):
    source, docid = scope.source, scope.docid
    # Export a legacy-compatible full-page view only when EVERY leaf region is complete.
    # A single recovered region can never create a completed full-page result.
    for n in complete:
        merged = dict(
            pdf_page=n,
            page_kind='metadata_index_only' if n in metadata_pages else 'complete_region_proposals',
            details=[],
            nodes=[],
            relations=[],
            measurements=[],
            tables=[],
            instructions=[],
            unresolved=[],
        )
        page_units = [u for u in leaves if u['pdf_page'] == n]
        for i, u in enumerate(page_units):
            value = json.loads(json.dumps(records[u['unit_id']]['extraction']))
            prefix = f'u{i}_'
            dmap = {d['id']: prefix + d['id'] for d in value['details']}
            nmap = {e['id']: prefix + e['id'] for e in value['nodes']}
            for d in value['details']:
                d['id'] = dmap[d['id']]
            for e in value['nodes']:
                e['id'] = nmap[e['id']]
                e['detail_id'] = dmap[e['detail_id']]
            for r in value['relations']:
                r['source'], r['target'] = nmap[r['source']], nmap[r['target']]
                if r.get('fastener_id') is not None:
                    r['fastener_id'] = nmap.get(r['fastener_id'])
                if r.get('engages_in') is not None:
                    r['engages_in'] = nmap.get(r['engages_in'])
                if r.get('passes_through'):
                    r['passes_through'] = [nmap[x] for x in r['passes_through'] if x in nmap]
                for participant in r.get('participants') or []:
                    participant['node_id'] = nmap[participant['node_id']]
            for m in value['measurements']:
                m['subject'] = nmap.get(m['subject'], dmap.get(m['subject']))
                if m.get('per_node_id'):
                    m['per_node_id'] = nmap[m['per_node_id']]
            for t in value['tables']:
                t['id'] = prefix + t['id']
            for instruction in value['instructions']:
                instruction['detail_id'] = dmap[instruction['detail_id']]
            for key in ['details', 'nodes', 'relations', 'measurements', 'tables', 'instructions', 'unresolved']:
                merged[key].extend(value[key])
        validate(merged, n)
        merged['_metadata'] = dict(
            source_document_id=docid,
            source_sha256=source['source_sha256'],
            review_status='proposed',
            full_page_scope_basis='all planned leaf regions have validated proposals',
            unit_ids=[u['unit_id'] for u in page_units],
        )
        dump(run / 'full/pages' / f'p{n:04}.json', merged)
    dump(
        run / 'full/summary.json',
        dict(
            document_id=docid,
            processed_content_pages=len(set(complete) - metadata_pages),
            metadata_only_pages=sorted(metadata_pages),
            review_status='proposed_not_engineer_verified',
        ),
    )


def _write_review(run, status, scope, found, questions, comparisons, crops, complete):
    source, identity = scope.source, scope.identity
    components, relations, rows = found.components, found.relations, found.rows
    links = '<p><a href="source.pdf">Original PDF</a> · <a href="coverage.json">Coverage</a> · <a href="cost_summary.json">Costs</a> · <a href="data/internal/components.json">Components (JSON)</a></p>'
    body = (
        '<p class="notice">Proposed knowledge. No human engineering approvals. ' + html.escape(status) + '</p>' + links
    )
    body += '<p><a href="data/article_db.json"><b>ARTICLE DB</b></a> · <a href="data/assembly_db.json"><b>ASSEMBLY DB</b></a> · <a href="data/questions.json"><b>Open questions</b></a> · <a href="data/internal/article_database.json">Article records (internal)</a> · <a href="data/internal/assembly_database.json">Assembly Database (JSON)</a> · <a href="data/internal/detail_outputs.json">Per-detail outputs (JSON)</a> · <a href="data/internal/article_index.json">Article index</a> · <a href="data/internal/reference_links.json">Cross-references</a></p>'
    body += f'<p>{len(complete)}/{source["page_count"]} pages have complete proposal coverage. {len(components)} article records; {len(relations)} relationships; {len(rows)} table rows.</p>'
    body += '<input id="search" aria-label="Search records" placeholder="Search article, description or source">'
    body += table(
        [
            dict(
                article_id=c['article_id'],
                description='; '.join(o['label'] for o in c['observations']),
                source_pages=sorted({o['provenance']['pdf_page'] for o in c['observations']}),
            )
            for c in components
        ],
        ['article_id', 'description', 'source_pages'],
    )
    body += '<h2>Conflicts and unresolved questions</h2>' + table(questions, ['category', 'message', 'provenance'])
    if comparisons:
        body += '<h2>Cross-document comparison</h2>' + table(
            comparisons,
            ['article_id', 'property_relationship', 'old_claim', 'new_evidence', 'source_pages_regions', 'assessment'],
        )
    body += '<h2>Source drawings and tables</h2>' + ''.join(
        '<details><summary>'
        + html.escape(c['title'])
        + '</summary><img loading="lazy" src="'
        + c['image']
        + '" alt="Source crop"><p>'
        + html.escape(str(c['provenance']))
        + '</p></details>'
        for c in crops
    )
    body += '<script>document.getElementById("search").oninput=function(){const query=this.value.toLowerCase();document.querySelectorAll("tbody tr").forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(query));};</script>'
    write_report(run / 'review.html', identity.get('document_name') or 'PDF knowledge review', body)


def export(run, units, identity, status, costs, compare):
    source = read(run / 'source.json')
    scope = _Scope(source, identity)
    verdicts, review_errors = _review_checks(run)
    found = _Collected()
    for path in sorted((run / 'proposals').glob('*.json')):
        _read_proposal(run, read(path), units, scope, verdicts, review_errors, found)
    crops = _render_crops(run, found.crop_plans)
    found.components = _components(found.registry, scope)
    conflicts = _material_conflicts(found.components)
    cross, comparisons = _compare_documents(compare, found.components, scope, found.questions)
    _review_findings(run, found.questions)
    catalogue = _catalogue_outputs(run, scope, found)
    _more_questions(found, catalogue[4], conflicts)
    questions = _write_data(run, scope, found, compare, cross, comparisons, catalogue)
    coverage, complete, metadata_pages, leaves = _coverage(run, units, found.records, source, status)
    dump(run / 'coverage.json', coverage)
    dump(run / 'cost_summary.json', costs)
    dump(
        run / 'document.json',
        dict(
            **source,
            **identity,
            document_id=scope.docid,
            sha256=source['source_sha256'],
            review_status='proposed',
            replay_manifest_version=1,
        ),
    )
    dump(run / 'components.json', found.components)
    dataset(run, 'all_proposals', list(found.records.values()))
    _write_full_pages(run, scope, found.records, complete, metadata_pages, leaves)
    _write_review(run, status, scope, found, questions, comparisons, crops, complete)
    return coverage


def export_with_context(out, source, units, costs, status):
    document = read(source / 'document.json')
    identity = Identity.model_validate({key: document[key] for key in Identity.model_fields}).model_dump()
    # Preserve the saved catalogue context so cross-page links and dimensions
    # still resolve when only a few target pages were re-extracted.
    refined_units = {unit['unit_id'] for unit in units}
    all_units = read(source / 'units.json')
    for unit in all_units:
        original = result_path(source, unit)
        if unit['unit_id'] in refined_units or not original.is_file():
            continue
        shutil.copy2(original, result_path(out, unit))
        for name in ('reviews', 'verifications'):
            artifact = source / name / original.name
            if artifact.is_file():
                shutil.copy2(artifact, out / name / artifact.name)
        image = f"p{unit['pdf_page']:04}.png"
        if not (out / 'images' / image).is_file():
            shutil.copy2(source / 'images' / image, out / 'images' / image)
    dump(out / 'units.json', all_units)
    export(out, all_units, identity, status, costs, [])
