"""Schemas and structural validator adapted from the existing catalogue worker."""

import math
import re
from typing import Literal
from facade_dspy.core.tool_protocol import ReplyRejected
from facade_dspy.knowledge import rules
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid')


# Generic vocabularies (manufacturer independent). 'other' is always allowed with a clarification.
SystemType = Literal['SG', 'CC', 'semi-SG']
ArticleType = Literal['bar', 'piece', 'parameter']
ProfileRole = Literal[tuple([*rules.classes(), 'other'])]
RelationType = Literal['clamped', 'bonded', 'fixed', 'supported', 'movement', 'insertion', 'other']
EvidenceStatus = Literal['explicit', 'visual', 'unresolved']
InsertionDirection = Literal['exterior_to_interior', 'interior_to_exterior', 'top_down', 'bottom_up', 'side', 'other']
ViewType = Literal['profile_2d', 'assembly_section_2d', 'assembly_isometric', 'assembly_orthographic', 'table']


class Detail(Record):
    id: str
    title: str
    drawing_refs: list[str]
    bbox: list[float] = Field(min_length=4, max_length=4)
    system_type: Literal['SG', 'CC', 'semi-SG'] | None = None
    position: str | None = None
    view_type: ViewType | None = None


class Node(Record):
    id: str
    detail_id: str
    article_id: str | None
    kind: str
    label: str
    material: str | None
    quantity: float | None
    callout: str | None
    bbox: list[float] = Field(min_length=4, max_length=4)
    article_type: Literal['bar', 'piece', 'parameter'] | None = None
    finish: str | None = None
    color: str | None = None
    profile_role: ProfileRole | None = None
    role_clarification: str | None = Field(default=None, description="Required when profile_role is 'other'.")
    evidence_status: EvidenceStatus | None = None
    inference_reason: str | None = None
    missing_information: list[str] | None = None


class RelationParticipant(Record):
    node_id: str
    role: str = Field(min_length=1)


class FixingOffset(Record):
    value: float
    unit: str | None
    from_datum: str
    to_datum: str
    evidence: str
    bbox: list[float] = Field(min_length=4, max_length=4)


class Relation(Record):
    source: str
    predicate: str
    target: str
    basis: Literal['explicit_text', 'drawing_reading', 'inference']
    condition: str | None
    bbox: list[float] = Field(min_length=4, max_length=4)
    evidence: str | None = Field(
        default=None,
        description='What on the page shows this relation: quoted text, or the callout/leader/contact seen in the drawing.',
    )
    fastener_id: str | None = None
    relation_type: RelationType | None = None
    relation_clarification: str | None = Field(default=None, description="Required when relation_type is 'other'.")
    system_part: SystemType | None = Field(
        default=None, description='Which system part this relation belongs to (needed in semi-SG details).'
    )
    passes_through: list[str] | None = Field(
        default=None, description='Node IDs the fastener passes through, in order.'
    )
    engages_in: str | None = Field(default=None, description='Node ID the fastener finally engages in.')
    insertion_direction: InsertionDirection | None = None
    evidence_status: EvidenceStatus | None = None
    inference_reason: str | None = None
    missing_information: list[str] | None = None
    participants: list[RelationParticipant] | None = None
    fixing_evidence: Literal['engagement', 'alignment', 'fixing_location'] | None = None
    fastener_position: str | None = None
    fastener_size: str | None = None
    distance_offsets: list[FixingOffset] | None = None


class EdgeReference(Record):
    rail_end: Literal['x0', 'x1'] | None
    measured_from: Literal['rail_end', 'dimension_line']
    offset: float | None = None
    offset_unit: str | None = None


class Measurement(Record):
    subject: str
    property: str
    value: float | str | list[float] | None
    unit: str | None
    datum: str | None
    condition: str | None
    bbox: list[float] = Field(min_length=4, max_length=4)
    evidence: str | None = None
    rail: str | None = None
    edge_reference: EdgeReference | None = None
    bound: Literal['exact', 'minimum', 'maximum', 'interval', 'approx'] | None = None
    per: str | None = None
    per_node_id: str | None = None


class TableRow(Record):
    cells: list[str | None]
    bbox: list[float] = Field(min_length=4, max_length=4)


class Table(Record):
    id: str
    title: str
    columns: list[str]
    units: list[str | None]
    rows: list[TableRow]
    footnotes: list[str]
    bbox: list[float] = Field(min_length=4, max_length=4)


class Instruction(Record):
    detail_id: str
    sequence: int | None
    text: str
    condition: str | None
    article_refs: list[str]
    bbox: list[float] = Field(min_length=4, max_length=4)


class PageResult(Record):
    pdf_page: int
    page_kind: str
    details: list[Detail]
    nodes: list[Node]
    relations: list[Relation]
    measurements: list[Measurement]
    tables: list[Table]
    instructions: list[Instruction]
    unresolved: list[str]


def _drawing_patterns():
    from facade_dspy.knowledge import rules

    return rules.DRAWING_REFERENCE_PATTERNS


def foreign_letters(value):
    """True when a controlled value or unit holds a letter outside English (Arabic, Cyrillic, accented...).
    Symbols are fine: degrees (45°), powers (mm², cm⁴) and the micro sign (µm)."""
    import unicodedata

    return any(not ch.isascii() and ch not in 'µμ' and unicodedata.category(ch).startswith('L') for ch in value or '')


def _bad_box(value):
    """True when this item, or anything inside it, carries a bbox that is not on the page."""
    if isinstance(value, dict):
        box = value.get('bbox')
        if box is not None:
            try:
                a, b, c, d = (float(x) for x in box)
            except (TypeError, ValueError):
                return True
            if not all(math.isfinite(x) for x in [a, b, c, d]) or not (0 <= a <= c <= 1 and 0 <= b <= d <= 1):
                return True
        return any(_bad_box(v) for k, v in value.items() if k != 'bbox')
    if isinstance(value, list):
        return any(_bad_box(v) for v in value)
    return False


def prune(result):
    """Drop only the items validate() would reject (a box off the page, a duplicate ID, a reference to
    a part or detail that is not on this region) instead of the whole region. Returns the pruned
    result and one note per dropped item; the original reply is kept by the caller."""
    import copy

    value = copy.deepcopy(result)
    notes = []

    def drop(kind, item, why):
        label = item.get('id') or item.get('label') or item.get('title') or ''
        if kind == 'relation':
            label = f"{item.get('source')} -{item.get('predicate')}-> {item.get('target')}"
        if kind == 'measurement':
            label = f"{item.get('subject')} {item.get('property')}"
        notes.append(f'Dropped {kind} {label}: {why}; original reply retained.')

    def unique(kind, items):
        kept, seen = [], set()
        for item in items:
            if item.get('id') in seen:
                drop(kind, item, 'duplicate ID')
                continue
            seen.add(item.get('id'))
            kept.append(item)
        return kept

    def repeated(items):
        ids = [item.get('id') for item in items]
        return {i for i in ids if ids.count(i) > 1}

    # A reference to a repeated ID cannot tell which item it meant (n1 the mullion or n1 the screw):
    # everything that uses it is dropped too, never relinked to the item that was kept.
    twice_details = repeated(value.get('details') or [])
    twice_nodes = repeated(value.get('nodes') or [])

    def keep(kind, items, problem):
        kept = []
        for item in items:
            why = problem(item)
            if why:
                drop(kind, item, why)
            else:
                kept.append(item)
        return kept

    value['details'] = keep(
        'detail',
        unique('detail', value.get('details') or []),
        lambda d: 'box is not on the page' if _bad_box(d) else None,
    )
    details = {d['id'] for d in value['details']}
    value['nodes'] = keep(
        'part',
        unique('part', value.get('nodes') or []),
        lambda n: (
            'box is not on the page'
            if _bad_box(n)
            else f"its detail ID {n.get('detail_id')} is used twice"
            if n.get('detail_id') in twice_details
            else None
            if n.get('detail_id') in details
            else 'its detail is not on this region'
        ),
    )
    nodes = {n['id'] for n in value['nodes']}
    for relation in value.get('relations') or []:
        # An empty entry in a fastener path or participant list names no part: remove the entry, as validate()
        # would otherwise refuse it (empty engages_in / fastener_id are already accepted there).
        path = relation.get('passes_through') or []
        parts = relation.get('participants') or []
        if '' in path or any(not p.get('node_id') for p in parts):
            if relation.get('passes_through') is not None:
                relation['passes_through'] = [x for x in path if x]
            if relation.get('participants') is not None:
                relation['participants'] = [p for p in parts if p.get('node_id')]
            notes.append(
                f"Removed empty part references from {relation.get('source')} -{relation.get('predicate')}-> "
                f"{relation.get('target')}; original reply retained."
            )

    def relation_problem(r):
        if _bad_box(r):
            return 'box is not on the page'
        path = [
            r.get('source'),
            r.get('target'),
            *(r.get('passes_through') or []),
            r.get('engages_in'),
            r.get('fastener_id'),
            *(p.get('node_id') for p in r.get('participants') or []),
        ]
        twice = [x for x in path if x and x in twice_nodes]
        if twice:
            return 'refers to a part ID used twice (' + ', '.join(map(str, twice)) + ')'
        missing = [x for x in path if x and x not in nodes]  # an empty reference names no part
        return 'refers to a part that is not on this region (' + ', '.join(map(str, missing)) + ')' if missing else None

    value['relations'] = keep('relation', value.get('relations') or [], relation_problem)
    for relation in value['relations']:
        offsets = relation.get('distance_offsets') or []
        kept = [o for o in offsets if not foreign_letters(o.get('unit'))]
        if len(kept) < len(offsets):
            notes.append(
                f"Dropped {len(offsets) - len(kept)} fixing offset(s) of {relation.get('source')} -{relation.get('predicate')}-> "
                f"{relation.get('target')}: unit is not English; original reply retained."
            )
            relation['distance_offsets'] = kept
    value['measurements'] = keep(
        'measurement',
        value.get('measurements') or [],
        lambda m: (
            'box is not on the page'
            if _bad_box(m)
            else f"unit {m.get('unit')!r} is not English"
            if foreign_letters(m.get('unit'))
            else f"offset unit {(m.get('edge_reference') or {}).get('offset_unit')!r} is not English"
            if foreign_letters((m.get('edge_reference') or {}).get('offset_unit'))
            else 'its subject ID is used twice'
            if m.get('subject') in twice_nodes | twice_details or m.get('per_node_id') in twice_nodes
            else 'its subject is not on this region'
            if m.get('subject') not in nodes | details
            else 'its per-part reference is not on this region'
            if m.get('per_node_id') not in (None, *nodes)
            else None
        ),
    )
    value['instructions'] = keep(
        'instruction',
        value.get('instructions') or [],
        lambda i: (
            'box is not on the page'
            if _bad_box(i)
            else 'its detail ID is used twice'
            if i.get('detail_id') in twice_details
            else None
            if i.get('detail_id') in details
            else 'its detail is not on this region'
        ),
    )
    tables = unique('table', value.get('tables') or [])
    for table in tables:
        table['rows'] = keep(
            f"row of table {table.get('id')}",
            table.get('rows') or [],
            lambda r: 'box is not on the page' if _bad_box(r) else None,
        )
    value['tables'] = keep(
        'table',
        tables,
        lambda t: 'box is not on the page' if _bad_box({k: v for k, v in t.items() if k != 'rows'}) else None,
    )
    if notes:
        value['unresolved'] = list(value.get('unresolved') or []) + notes
    return value, notes


def validate(result, n, drawing_patterns=None):
    obj = PageResult.model_validate(result)
    if obj.pdf_page != n:
        raise ReplyRejected('Wrong source page')
    details = {d.id for d in obj.details}
    nodes = {node.id for node in obj.nodes}
    if len(nodes) != len(obj.nodes) or len(details) != len(obj.details):
        raise ReplyRejected('Duplicate local IDs')
    for node in obj.nodes:
        if node.detail_id not in details:
            raise ReplyRejected(f'Unknown detail: {node.detail_id}')
        # Drawing-ID patterns come from configuration (rules.py); none are hard-coded here.
        patterns = _drawing_patterns() if drawing_patterns is None else drawing_patterns
        if node.article_id and any(re.match(p + r'(?:\b|$)', node.article_id.strip(), re.I) for p in patterns):
            raise ReplyRejected('Drawing ID used as article')
    for rel in obj.relations:
        if rel.source not in nodes or rel.target not in nodes:
            raise ReplyRejected(f'Relation references undefined node: {rel.source} -> {rel.target}')
        for ref in [
            *(rel.passes_through or []),
            *([rel.engages_in] if rel.engages_in else []),
            *([rel.fastener_id] if rel.fastener_id else []),
        ]:
            if ref not in nodes:
                raise ReplyRejected(f'Relation fastener path references undefined node: {ref}')
        if any(p.node_id not in nodes for p in rel.participants or []):
            raise ReplyRejected('Relation participant references undefined node')
    for m in obj.measurements:
        if m.subject not in nodes | details:
            raise ReplyRejected(f'Measurement references undefined subject: {m.subject}')
        if m.per_node_id is not None and m.per_node_id not in nodes:
            raise ReplyRejected(f'Measurement quantity references undefined node: {m.per_node_id}')
    for ins in obj.instructions:
        if ins.detail_id not in details:
            raise ReplyRejected('Instruction references undefined detail')
    for table in obj.tables:
        if len(table.columns) != len(table.units) or any(len(row.cells) != len(table.columns) for row in table.rows):
            raise ReplyRejected(f'Inconsistent table width: {table.id}')

    def boxes(value):
        if isinstance(value, dict):
            if 'bbox' in value:
                a, b, c, d = value['bbox']
                if not all(math.isfinite(x) for x in [a, b, c, d]) or not (0 <= a <= c <= 1 and 0 <= b <= d <= 1):
                    raise ReplyRejected('Invalid source bounding box')
            for v in value.values():
                boxes(v)
        elif isinstance(value, list):
            for v in value:
                boxes(v)

    boxes(obj.model_dump())

    def finite(value):
        if isinstance(value, float) and not math.isfinite(value):
            raise ReplyRejected('Non-finite numeric value')
        if isinstance(value, dict):
            for v in value.values():
                finite(v)
        elif isinstance(value, list):
            for v in value:
                finite(v)

    finite(obj.model_dump())
    if len({t.id for t in obj.tables}) != len(obj.tables):
        raise ReplyRejected('Duplicate table IDs within one region')
    # Catalogues are read in English. A stray non-English printed word (a label, a title) does not reject
    # the page, but controlled vocabulary and units written as free strings must be English so the rules
    # can read them. Unit symbols (°, ², ⁴, µ) are fine; prune() drops a measurement with a non-English unit
    # before this check, so only that measurement is lost, never the region.
    controlled = [('page_kind', obj.page_kind)]
    controlled += [('node kind', n.kind) for n in obj.nodes]
    controlled += [('predicate', r.predicate) for r in obj.relations]
    controlled += [('participant role', p.role) for r in obj.relations for p in (r.participants or [])]
    controlled += [('fixing offset unit', o.unit) for r in obj.relations for o in (r.distance_offsets or [])]
    controlled += [('measurement property', m.property) for m in obj.measurements]
    controlled += [('unit', m.unit) for m in obj.measurements]
    controlled += [('unit', m.edge_reference.offset_unit) for m in obj.measurements if m.edge_reference]
    for name, value in controlled:
        if foreign_letters(value):
            raise ReplyRejected(f'{name} must use the English vocabulary: {value!r}')
    return obj.model_dump()


class SourceText(Record):
    text: str
    bbox: list[float] = Field(min_length=4, max_length=4)


class VisualResult(Record):
    unit_id: str
    source_text: list[SourceText]
    extraction: PageResult


class Identity(Record):
    manufacturer_brand: str | None
    legal_manufacturer: str | None
    system_id: str | None
    document_name: str | None
    edition: str | None
    copyright_notice: str | None
    evidence_pages: list[int]
    unresolved: list[str]


class ReviewFinding(Record):
    severity: Literal['question', 'error']
    message: str
    bbox: list[float] = Field(min_length=4, max_length=4)


class VisualReview(Record):
    unit_id: str
    findings: list[ReviewFinding]
    scope: str


class RelationVerdict(Record):
    claim_id: str | None = None
    source: str
    predicate: str
    target: str
    verdict: Literal['supported', 'unsupported', 'uncertain']
    reason: str
    bbox: list[float] = Field(min_length=4, max_length=4)
    observed_contact: bool | None = None
    observed_insertion_target: str | None = None


class RelationCheck(Record):
    unit_id: str
    verdicts: list[RelationVerdict]


# ---------------------------------------------------------------------------------------------
# Output contract: ARTICLE DATABASE and ASSEMBLY DATABASE (one file per detail or per catalogue).
# Every value carries its evidence; unknown values stay null and are listed in missing_information.


class SourceRef(Record):
    page: int
    kind: Literal['detail', 'table', 'profile_drawing', 'text', 'other']
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    text: str | None = None


class Value(Record):
    value: float | str | list[float] | bool | None
    unit: str | None = None
    bound: Literal['exact', 'minimum', 'maximum', 'interval', 'approx'] | None = None
    condition: str | None = None
    datum: str | None = None
    evidence: list[SourceRef] = Field(default_factory=list)


class EdgeSpacing(Value):
    """End-to-centre distance from a rail end (x0 or x1) to the centre of the nearest article.
    When the catalogue measures to a dimension line, the line offset is added or subtracted."""

    edge_reference: EdgeReference | None = None
    rail: str | None = None
    printed_value: float | list[float] | str | None = Field(
        default=None, description='Value as printed, before the dimension-line offset.'
    )
    offset_applied: Literal['added', 'subtracted', 'none'] | None = None


class Spacing(Value):
    """Centre-to-centre distance between neighbouring articles on the same rail."""

    rail: str | None = None


class Quantity(Value):
    per: str | None = None
    per_article: str | None = None
    per_occurrence_id: str | None = None


class ArticleRecord(Record):
    profile_id: str | None = Field(description='Article ID as printed; null when no article ID is printed.')
    label: str | None = None
    occurrence_id: str | None = None
    profile_role: ProfileRole
    role_clarification: str | None = None
    article_type: ArticleType | None
    system: list[SystemType] = Field(default_factory=list)
    depth: Value | None = None
    edge_spacing: EdgeSpacing | None = None
    spacing: Spacing | None = None
    quantity: Quantity | None = None
    material: Value | None = None
    finish: Value | None = None
    color: Value | None = None
    other: dict[str, Value] = Field(default_factory=dict, description='All else found about this article.')
    sources: list[SourceRef] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    evidence_status: EvidenceStatus
    inference_reason: str | None = None
    missing_information: list[str] = Field(default_factory=list)


class Participant(Record):
    article: str = Field(description='profile_id, or the label of an article without an ID.')
    role: str
    occurrence_id: str | None = None


class DistanceOffset(Value):
    from_datum: str | None = None
    to_datum: str | None = None


class FastenerAssignment(Record):
    article_id: str | None
    type: str | None
    size: str | None = None
    occurrence_id: str | None = None
    passes_through: list[str] = Field(default_factory=list)
    path_occurrence_ids: list[str] = Field(default_factory=list)
    engages_in: str | None = None
    engages_in_occurrence_id: str | None = None
    insertion_direction: InsertionDirection | None = None
    position: str | None = None
    distance_offset: list[DistanceOffset] = Field(default_factory=list)
    edge_spacing: EdgeSpacing | None = None
    spacing: Spacing | None = None
    quantity: Quantity | None = None


class AssemblyRecord(Record):
    assembly_id: str
    detail_id: str
    page: int
    view_type: ViewType | None = None
    system_part: SystemType | None = None
    relation: RelationType
    relation_clarification: str | None = None
    participants: list[Participant] = Field(min_length=2)
    fastener_assigned: FastenerAssignment | None = Field(default=None, description="Only when relation is 'fixed'.")
    position: str | None = None
    orientation: str | None = None
    sequence: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    cross_references: list[SourceRef] = Field(default_factory=list)
    other: dict[str, Value] = Field(default_factory=dict, description='All else found about this relation.')
    evidence: list[SourceRef] = Field(min_length=1)
    evidence_status: EvidenceStatus
    inference_reason: str | None = None
    missing_information: list[str] = Field(default_factory=list)


class DetailSystem(Record):
    type: SystemType | None
    evidence: list[str] = Field(default_factory=list)
    evidence_status: EvidenceStatus
    declared_type: SystemType | None = None
    per_axis: dict[Literal['vertical', 'horizontal'], SystemType] | None = Field(
        default=None, description='semi-SG only: which system each frame axis uses (e.g. vertical CC, horizontal SG).'
    )


class DetailOutput(Record):
    catalogue: str
    page: int
    detail_id: str
    title: str | None = None
    view_type: ViewType | None = None
    position: str | None = None
    system: DetailSystem
    article_database: list[ArticleRecord]
    assembly_database: list[AssemblyRecord]
    unresolved: list[str] = Field(default_factory=list)


def validate_output(value):
    """Structural rules of the output contract that a JSON schema alone cannot express."""
    obj = DetailOutput.model_validate(value)
    known = {a.profile_id for a in obj.article_database if a.profile_id} | {
        a.label for a in obj.article_database if a.label
    }
    occurrences = {a.occurrence_id: {a.profile_id, a.label} for a in obj.article_database if a.occurrence_id}
    for article in obj.article_database:
        if article.article_type != 'piece' and (article.edge_spacing or article.spacing):
            raise ValueError('edge_spacing/spacing only belong to pieces')
        if article.profile_role == 'other' and not (article.role_clarification or '').strip():
            raise ValueError("profile_role 'other' needs role_clarification")
        if article.evidence_status == 'visual' and not (article.inference_reason or '').strip():
            raise ValueError('Visual evidence needs inference_reason')
    for item in obj.assembly_database:
        if item.relation == 'other' and not (item.relation_clarification or '').strip():
            raise ValueError("relation 'other' needs relation_clarification")
        if item.fastener_assigned is not None and item.relation != 'fixed':
            raise ValueError("fastener_assigned is only allowed when relation is 'fixed'")
        if item.evidence_status == 'visual' and not (item.inference_reason or '').strip():
            raise ValueError('Visual evidence needs inference_reason')
        if obj.system.type == 'semi-SG' and item.system_part is None:
            raise ValueError('semi-SG details need system_part on every relation')
        refs = [p.article for p in item.participants]
        for participant in item.participants:
            if participant.occurrence_id and participant.article not in occurrences.get(
                participant.occurrence_id, set()
            ):
                raise ValueError('Participant occurrence does not match its article')
        if item.fastener_assigned:
            fastener = item.fastener_assigned
            refs += fastener.passes_through + ([fastener.engages_in] if fastener.engages_in else [])
            if fastener.occurrence_id and fastener.occurrence_id not in occurrences:
                raise ValueError('Unknown fastener occurrence')
            if fastener.path_occurrence_ids and (
                len(fastener.path_occurrence_ids) != len(fastener.passes_through)
                or any(
                    ref not in occurrences.get(ident, set())
                    for ref, ident in zip(fastener.passes_through, fastener.path_occurrence_ids)
                )
            ):
                raise ValueError('Fastener path occurrence does not match its article')
            if fastener.engages_in_occurrence_id and fastener.engages_in not in occurrences.get(
                fastener.engages_in_occurrence_id, set()
            ):
                raise ValueError('Fastener engagement occurrence does not match its article')
        for ref in refs:
            if ref not in known:
                raise ValueError(f'Relation references unknown article: {ref}')
    return obj.model_dump()


# ---------------------------------------------------------------------------------------------
# Catalogue deliverables (classification process): ARTICLE DB = one record per article across the
# whole catalogue; ASSEMBLY DB = every verified relation. Field order follows the deliverables list.


class Occurrence(Record):
    page: int
    detail_id: str
    occurrence_id: str | None = None
    label: str | None = None
    view_type: ViewType | None = None


class CatalogueArticle(Record):
    profile_id: str | None = Field(description='Article ID as printed; null only for a part shown without an ID.')
    profile_role: str = Field(
        description='A role from knowledge/classes.json; a part with no class has its printed name; other when nothing printed names it.'
    )
    role_clarification: str | None = None
    article_type: ArticleType | None = Field(description='Fabrication (FWR) type: bar, piece or parameter.')
    depth: Value | None = Field(default=None, description="The bar's or piece's own depth.")
    constraint: Value | None = Field(
        default=None,
        description="Printed size that is not the article's depth: a parameter's size (gasket '5 mm') or a "
        'printed range of any article; a number, or [min, max] with bound interval.',
    )
    edge_spacing: EdgeSpacing | None = Field(default=None, description='Pieces only.')
    spacing: Spacing | None = Field(default=None, description='Pieces only.')
    quantity: Quantity | None = None
    material: Value | None = None
    finish: Value | None = None
    color: Value | None = None
    other: dict[str, Value] = Field(default_factory=dict, description='All else found.')
    label: str | None = None
    systems: list[SystemType] = Field(default_factory=list)
    occurrences: list[Occurrence] = Field(min_length=1)
    sources: list[SourceRef] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    evidence_status: EvidenceStatus
    missing_information: list[str] = Field(default_factory=list)


class CatalogueAssembly(AssemblyRecord):
    catalogue: str
    detail_title: str | None = None


class ArticleDB(Record):
    catalogue: str
    articles: list[CatalogueArticle]


class AssemblyDB(Record):
    catalogue: str
    assemblies: list[CatalogueAssembly]


def validate_deliverables(article_db, assembly_db):
    """Process rules the JSON schema cannot express: pieces-only spacing, unique article IDs,
    fastener only on 'fixed', participants must exist in the Article DB."""
    articles = ArticleDB.model_validate(article_db)
    assemblies = AssemblyDB.model_validate(assembly_db)
    ids = [a.profile_id for a in articles.articles if a.profile_id]
    if len(ids) != len(set(ids)):
        raise ValueError('Article DB has duplicate profile_id records')
    known = set(ids) | {a.label for a in articles.articles if a.label}
    for article in articles.articles:
        if article.article_type != 'piece' and (article.edge_spacing or article.spacing):
            raise ValueError(f'edge_spacing/spacing only belong to pieces: {article.profile_id or article.label}')
    for item in assemblies.assemblies:
        if item.fastener_assigned is not None and item.relation != 'fixed':
            raise ValueError("fastener_assigned is only allowed when relation is 'fixed'")
        if item.relation == 'other' and not (item.relation_clarification or '').strip():
            raise ValueError("relation 'other' needs relation_clarification")
        for participant in item.participants:
            if participant.article not in known:
                raise ValueError(f'Assembly participant not in Article DB: {participant.article}')
    return articles.model_dump(), assemblies.model_dump()


class ReviewRelation(Record):
    """One relationship of this article with other articles, as the reviewer checks it on the page."""

    relation: str = Field(
        description='Relation type: clamped, bonded, fixed, supported, movement or insertion; "other: <clarification>" otherwise.'
    )
    role: str = Field(description='Role of this article in the relation, e.g. source or target.')
    with_: list[str] = Field(alias='with', description='profile_id of the other articles in the relation.')
    fastener: str | None = Field(
        default=None,
        description="Fastener article number, or its type when no article is printed; only for relation 'fixed', omitted when unknown.",
    )
    page: int = Field(description='Physical PDF page where the relation is shown.')
    system: SystemType | None = Field(
        default=None, description='System part the relation belongs to (SG, CC or semi-SG); omitted when not stated.'
    )

    @model_validator(mode='after')
    def optional_fields(self):
        for name in ('fastener', 'system'):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f'{name} must be omitted when unavailable')
        if self.fastener is not None and self.relation != 'fixed':
            raise ValueError('fastener only belongs to fixed')
        return self


class ReviewArticle(Record):
    """One article (profile_id) with its values as printed strings and its relations. Check each value
    against the listed pages of the PDF; null means the source does not settle it (see questions.json)."""

    profile_id: str = Field(description='Article number as printed in the catalogue.')
    profile_role: str = Field(
        description='A role from knowledge/classes.json; a part with no class has its printed name; other when nothing printed names it.'
    )
    article_type: ArticleType | None = Field(
        description='bar (cut to length), piece (discrete item placed at intervals) or parameter (e.g. a gasket length); null when not settled.'
    )
    depth: str | None = Field(description='Profile depth with its unit, e.g. "150 mm".')
    constraint: str | None = Field(
        default=None,
        description='Printed size that is not the depth: a parameter\'s size or a printed range, e.g. "6-7 mm".',
    )
    edge_spacing: str | None = Field(
        description='Pieces only: distance from the rail end to the centre of the first piece.'
    )
    spacing: str | None = Field(
        description='Pieces only: centre-to-centre spacing, with its bound when printed, e.g. "max 300 mm".'
    )
    quantity: str | None = Field(description='Quantity with its basis when printed, e.g. "2 per joint".')
    material: str | None = Field(description='Material as printed.')
    finish: str | None = Field(description='Finish as printed.')
    color: str | None = Field(description='Colour as printed.')
    other: dict[str, str] = Field(
        description='Any other printed value of the article, by name (for bars and parameters this includes printed spacing).'
    )
    pages: list[int] = Field(description='Physical PDF pages where the article appears, sorted.')
    relations: list[ReviewRelation] = Field(description='Relationships of this article with other articles.')
    conflicts: list[str] | None = Field(
        default=None, description='Different values printed for the same field; omitted when there are none.'
    )

    @model_validator(mode='after')
    def contract(self):
        if self.article_type != 'piece' and (self.edge_spacing is not None or self.spacing is not None):
            raise ValueError('spacing only belongs to pieces')
        if 'conflicts' in self.model_fields_set and not self.conflicts:
            raise ValueError('conflicts must be omitted when empty')
        if self.pages != sorted(set(self.pages)):
            raise ValueError('pages must be sorted and unique')
        forbidden = {
            'bbox',
            'evidence',
            'sources',
            'occurrence_id',
            'detail_id',
            'assembly_id',
            'evidence_status',
            'inference_reason',
        }
        if forbidden.intersection(self.other):
            raise ValueError('Internal metadata is not reviewer data')
        return self


class ReviewView(Record):
    """Reviewer view of one catalogue: a pure projection of article_db.json and assembly_db.json with plain
    string values and no boxes or internal IDs. A technical reviewer checks it against the PDF."""

    catalogue: str = Field(description='Catalogue name.')
    articles: list[ReviewArticle] = Field(description='One entry per profile_id.')

    @model_validator(mode='after')
    def unique_articles(self):
        ids = [a.profile_id for a in self.articles]
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate profile_id in review')
        return self
