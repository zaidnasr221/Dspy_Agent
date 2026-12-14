"""The deliverables of a run: from the facts collected from its readings (readings.py), the catalogue unit
(units.py), the catalogue databases, the article table, the published files and the reviewer's questions,
written under data/; plus its coverage and full page records."""

from facade_dspy.output.published import apply_answers, lowercase, publish, references
from facade_dspy.output.article_table import (
    link_edge_offsets,
    build_article_table,
    article_table_review_questions,
    article_table_value_questions,
)
import json
import os

from facade_dspy.catalogue.catalogue_databases import build_databases
from facade_dspy.catalogue import articles as article_index
from facade_dspy.catalogue import assembly as detail_assembly
from facade_dspy.document import references as cross_references
from facade_dspy.catalogue import deliverables
from facade_dspy.catalogue.conflicts import is_ditto
from facade_dspy.core.storage import read, dump
from facade_dspy.catalogue.lengths import LENGTH_FIELDS
from facade_dspy.output.article_table import is_offset_fact
from facade_dspy.output.questions import public, question, tidy
from facade_dspy.output.units import UNIT_PAGES, catalogue_unit, fill_row_units, fill_units
from facade_dspy.output.readings import Collected, Scope, components, read_proposal, review_checks

DITTO = 'Ditto mark needs a source value'
DELIVERABLE_FILES = ('article_db.json', 'relation_db.json', 'questions.json', 'references.json')

def intermediate(run, name, rows):
    """Intermediate datasets the deliverables are built from; the proposals, detail_outputs and the deliverables
    already carry their content, so they are written only for tests and debugging (FACADE_INTERMEDIATE_FILES=1)."""
    if os.environ.get('FACADE_INTERMEDIATE_FILES') == '1':
        dump(run / 'data/internal' / f'{name}.json', rows)

def dataset(run, name, rows):
    """JSON only. Deliverable files go to data/, intermediate datasets to data/internal/."""
    dump(run / 'data' / (f'{name}.json' if f'{name}.json' in DELIVERABLE_FILES else f'internal/{name}.json'), rows)

# What a reader of the results needs: the two deliverables and the open questions. Everything else
# is intermediate data (kept for replay, audits and the analysis tools) under data/internal/.

def _review_findings(run, questions):
    for path in sorted((run / 'reviews').glob('*.json')):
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
    """The catalogue's base unit (output/units.py), read from the first pages' native or OCR text, given to every
    length printed without a unit; the unit and its page are recorded in data/internal/catalogue_unit.json."""
    texts = {}
    for number in range(1, UNIT_PAGES + 1):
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
    filled = fill_units(
        measurements, unit, lambda m: article_index.field_name(m['property']) in LENGTH_FIELDS or is_offset_fact(m)
    )
    dump(run / 'data/internal/catalogue_unit.json', dict(unit=unit, pdf_page=page, filled_measurements=filled))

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
    _apply_catalogue_unit(run, measurements)
    # Separately printed offsets are linked once, so article_db and the article table use the same offset.
    found.edge_linked = link_edge_offsets(
        measurements, {n['canonical_id']: n.get('canonical_component_id') or n['canonical_id'] for n in entities}
    )
    article_database, assembly_database = build_databases(components, entities, details, found.edge_linked, relations)
    index = article_index.build_index(article_database)
    article_database, link_issues = article_index.link(article_database, index)
    reference_links = cross_references.find(
        details, instructions, questions, transcription, relations, measurements, read(run / 'reference_index.json')
    )
    profile_regions = {
        r['unit']['unit_id'] for r in found.records.values() if r['extraction']['page_kind'] == 'profile_drawings'
    }
    outputs, output_issues = detail_assembly.detail_outputs(
        identity.get('document_name') or source.get('file_name') or docid,
        details,
        entities,
        article_database,
        assembly_database,
        index,
        reference_links,
        transcription,
        profile_regions,
        measurements,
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
        question('unresolved_reference', r['quote'], r['provenance'])
        for r in reference_links
        if r['status'] == 'unresolved'
    )
    # what each published relation leaves out is asked once, naming its parts (published._review)
    return article_database, assembly_database, index, reference_links, outputs

def _more_questions(found, outputs):
    """Article-table review questions and unresolved ditto marks."""
    questions, records, measurements, rows = found.questions, found.records, found.measurements, found.rows
    piece_layout_pages = {
        record['extraction']['pdf_page']
        for record in records.values()
        if record['extraction']['page_kind'] == 'piece_layout'
    }
    questions.extend(article_table_review_questions(outputs, measurements, piece_layout_pages))
    for row in rows:
        for field, value in zip(row['headers'], row['cells']):
            if is_ditto(value):
                questions.append(question('unresolved_ditto', DITTO, row['provenance'], field=field, mark=value))
    for fact in measurements:
        if is_ditto(fact.get('value')):
            where = fact['provenance']
            questions.append(question('unresolved_ditto', DITTO, where, field=fact['property'], mark=fact['value']))

def _write_data(run, scope, found, catalogue, fill=None):
    """Datasets, the two deliverables and the questions for the reviewer. fill: a step that completes the
    detail outputs before the deliverables are built (the dspy_steps side tool); the main run has none."""
    identity, source, docid = scope.identity, scope.source, scope.docid
    article_database, assembly_database, index, reference_links, outputs = catalogue
    if fill is not None:
        outputs = fill(outputs)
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
        measurements=measurements,
        tables=found.tables,
        table_rows=found.rows,
        instructions=found.instructions,
    )
    for name, data in collections.items():
        intermediate(run, name, data)
    intermediate(run, 'article_database', article_database)
    intermediate(run, 'article_index', index)
    dump(run / 'data/internal/reference_links.json', reference_links)
    dump(run / 'data/internal/detail_outputs.json', outputs)
    # Final deliverables of the classification process (catalogue-wide ARTICLE DB and ASSEMBLY DB).
    catalogue_name = identity.get('document_name') or source.get('file_name') or docid
    unit = read(run / 'data/internal/catalogue_unit.json')['unit']
    fill_row_units(outputs, unit)  # a table cell's size without a printed unit is in the catalogue's unit
    try:
        dropped = []
        article_db, assembly_db = deliverables.build(catalogue_name, outputs, dropped)
        questions.extend(question('deliverable_invalid', why[:500], dict(pdf_page=None)) for why in dropped)
    except ValueError as error:
        article_db, assembly_db = (
            dict(catalogue=catalogue_name, articles=[]),
            dict(catalogue=catalogue_name, assemblies=[]),
        )
        questions.append(question('deliverable_invalid', str(error)[:500], dict(pdf_page=None)))
    outside = deliverables.out_of_scope_ids(outputs)
    in_scope = [m for m in found.edge_linked if m.get('canonical_subject_id') not in outside]
    table_data = build_article_table(article_db, in_scope, reference_links, transcription)
    questions.extend(article_table_value_questions(table_data))
    published, assemblies, review = publish(article_db, assembly_db, table_data, unit)
    questions += [q for q in review if q['category'] != 'evidence']
    # The reviewer's answers (answers.json in the results folder) fill their fields and close their questions.
    if (run / 'answers.json').exists():
        try:
            answers = read(run / 'answers.json')
        except ValueError as error:  # not valid JSON: nothing is applied, and the reviewer is told why
            answers, questions = [], [*questions, question('invalid_answer', f'answers.json: {error}', {})]
        published, questions = apply_answers(published, questions, answers)
    # Every question listed once and in order (page, then category), the review's and the answers' included.
    questions, model_notes = tidy(questions)
    dump(run / 'data/internal/model_notes.json', model_notes)
    # Every text in lowercase so one word is never two values; each profile_id stays as printed.
    published, assemblies = lowercase(published), lowercase(assemblies)
    # questions.json holds what the reviewer must answer; the source of each value is in internal/evidence.json.
    dataset(run, 'questions', public(questions))
    dataset(run, 'evidence', public([q for q in review if q['category'] == 'evidence']))
    dump(run / 'data/article_db.json', published)
    dataset(run, 'references', references(article_db))
    dump(run / 'data/relation_db.json', assemblies)
    # The full internal records the deliverables are projected from, for tracing a value back.
    intermediate(run, 'catalogue_articles', article_db)
    intermediate(run, 'catalogue_assemblies', assembly_db)
    intermediate(run, 'article_table', table_data)
    for output in outputs:
        intermediate(run, 'details/' + detail_assembly.file_name(output).removesuffix('.json'), output)
    intermediate(run, 'assembly_database', assembly_database)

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
    return coverage

def export(run, units, identity, status, costs, fill=None):
    source = read(run / 'source.json')
    scope = Scope(source, identity)
    verdicts, review_errors = review_checks(run)
    found = Collected()
    for path in sorted((run / 'proposals').glob('*.json')):
        read_proposal(run, read(path), units, scope, verdicts, review_errors, found)
    found.components = components(found.registry, scope)
    _review_findings(run, found.questions)
    catalogue = _catalogue_outputs(run, scope, found)
    _more_questions(found, catalogue[4])
    _write_data(run, scope, found, catalogue, fill)
    coverage = _coverage(run, units, found.records, source, status)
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
    return coverage
