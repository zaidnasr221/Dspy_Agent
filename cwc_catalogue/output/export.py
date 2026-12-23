"""The deliverables of a run: from the facts collected from its readings (readings.py), the catalogue unit
(units.py), the catalogue databases, the article table, the published files and the reviewer's questions,
written under data/; plus its coverage and full page records."""

from cwc_catalogue.output.published import apply_answers, lowercase, publish, references
from cwc_catalogue.output.article_table import (
    link_edge_offsets,
    build_article_table,
    article_table_review_questions,
    article_table_value_questions,
)
from collections import Counter, defaultdict
import json
import os

from cwc_catalogue.postprocess.catalogue_databases import build_databases
from cwc_catalogue.postprocess import articles as article_index
from cwc_catalogue.postprocess import assembly as detail_assembly
from cwc_catalogue.document import references as cross_references
from cwc_catalogue.postprocess import deliverables
from cwc_catalogue.document import views as drawn_views
from cwc_catalogue.postprocess.conflicts import is_ditto
from cwc_catalogue.core.storage import read, dump
from cwc_catalogue.postprocess.lengths import LENGTH_FIELDS
from cwc_catalogue.output.article_table import is_offset_fact
from cwc_catalogue.output.questions import public, question, tidy
from cwc_catalogue.output.units import UNIT_PAGES, catalogue_unit, fill_row_units, fill_units
from cwc_catalogue.output.ocr_check import FILE as OCR_CHECK, findings
from cwc_catalogue.output.readings import Collected, Scope, components, read_proposal, review_checks
from cwc_catalogue.output.readings import separate_columns, system_names

DITTO = 'Ditto mark needs a source value'

def intermediate(run, name, rows):
    """Intermediate datasets the deliverables are built from; the proposals, detail_outputs and the deliverables
    already carry their content, so they are written only for tests and debugging (CWC_INTERMEDIATE_FILES=1)."""
    if os.environ.get('CWC_INTERMEDIATE_FILES') == '1':
        dump(run / 'data/internal' / f'{name}.json', rows)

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

def _apply_catalogue_unit(run, measurements, transcription):
    """The catalogue's base unit (output/units.py), read from the first pages' native text and the model's
    transcription of them (a scanned page has no native text), given to every length printed without a unit; the
    unit and its page are recorded in data/internal/catalogue_unit.json."""
    texts = defaultdict(list)
    for number in range(1, UNIT_PAGES + 1):
        page = run / 'index' / f'p{number:04}.json'
        if page.exists():
            texts[number].append(read(page).get('native_text') or '')
    for span in transcription:
        texts[span['provenance']['pdf_page']].append(span['text'])
    unit, page = catalogue_unit({number: '\n'.join(parts) for number, parts in texts.items()})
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
    _apply_catalogue_unit(run, measurements, transcription)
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

def _write_data(run, scope, found, catalogue):
    """Datasets, the two deliverables and the questions for the reviewer. Returns why the deliverables could not be
    built (they are then empty), or None."""
    identity, source, docid = scope.identity, scope.source, scope.docid
    article_database, assembly_database, index, reference_links, outputs = catalogue
    questions, measurements, relations = found.questions, found.measurements, found.relations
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
    dump(run / 'data/internal/detail_outputs.json', outputs)
    # Final deliverables of the classification process (catalogue-wide ARTICLE DB and ASSEMBLY DB).
    catalogue_name = identity.get('document_name') or source.get('file_name') or docid
    unit = read(run / 'data/internal/catalogue_unit.json')['unit']
    fill_row_units(outputs, unit)  # a table cell's size without a printed unit is in the catalogue's unit
    failed = None
    try:
        dropped = []
        article_db, relation_db = deliverables.build(catalogue_name, outputs, dropped)
        questions.extend(question('deliverable_invalid', why[:500], dict(pdf_page=None)) for why in dropped)
    except ValueError as error:
        article_db, relation_db = (
            dict(catalogue=catalogue_name, articles=[]),
            dict(catalogue=catalogue_name, assemblies=[]),
        )
        failed = str(error)[:500]
        questions.append(question('deliverable_invalid', failed, dict(pdf_page=None)))
    outside = deliverables.out_of_scope_ids(outputs)
    in_scope = [m for m in found.edge_linked if m.get('canonical_subject_id') not in outside]
    table_data = build_article_table(article_db, in_scope, reference_links)
    questions.extend(article_table_value_questions(table_data))
    published, assemblies, review = publish(article_db, relation_db, table_data, unit)
    questions += review
    # The reviewer's answers (answers.json in the results folder) fill their fields and close their questions.
    if (run / 'answers.json').exists():
        try:
            answers = read(run / 'answers.json')
        except ValueError as error:  # not valid JSON: nothing is applied, and the reviewer is told why
            answers, questions = [], [*questions, question('invalid_answer', f'answers.json: {error}', {})]
        published, questions = apply_answers(published, questions, answers)
    # Every question listed once and in order (page, then category), the review's and the answers' included.
    questions = tidy(questions)
    # Every text in lowercase so one word is never two values; each profile_id stays as printed.
    published, assemblies = lowercase(published), lowercase(assemblies)
    dump(run / 'data/questions.json', public(questions))  # what the reviewer must answer
    dump(run / 'data/article_db.json', published)
    dump(run / 'data/references.json', references(article_db))
    dump(run / 'data/relation_db.json', assemblies)
    # The full internal records the deliverables are projected from, for tracing a value back.
    intermediate(run, 'catalogue_articles', article_db)
    intermediate(run, 'catalogue_assemblies', relation_db)
    intermediate(run, 'article_table', table_data)
    for output in outputs:
        intermediate(run, 'details/' + detail_assembly.file_name(output).removesuffix('.json'), output)
    intermediate(run, 'assembly_database', assembly_database)
    return failed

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

def export(run, units, identity, status, costs):
    # the field names and table cells kept to publish faster belong to this catalogue: forgotten before and after
    article_index.clear_caches()
    try:
        return _export(run, units, identity, status, costs)
    finally:
        article_index.clear_caches()

def _export(run, units, identity, status, costs):
    source = read(run / 'source.json')
    scope = Scope(source, identity)
    verdicts, review_errors = review_checks(run)
    found = Collected()
    for path in sorted((run / 'proposals').glob('*.json')):
        read_proposal(run, read(path), units, scope, verdicts, review_errors, found)
    system_names(found.rows, found.registry)
    separate_columns(found.registry)
    found.components = components(found.registry, scope)
    _review_findings(run, found.questions)
    catalogue = _catalogue_outputs(run, scope, found)
    _more_questions(found, catalogue[4])
    # 3D views are not read (reading.md); one drawn almost without slanted lines may be a 2D drawing lost
    not_read = drawn_views.views_not_read(run, found.records)
    found.questions.extend(
        question(
            'view_not_read_looks_flat',
            f"'{view['title']}' was taken for a 3D view and not read, but the PDF draws it with almost no slanted "
            'line: if it is a 2D drawing, its parts and relations are missing',
            dict(pdf_page=view['page'], bbox=view['bbox']),
        )
        for view in not_read
        if drawn_views.flat(view)
    )
    found.questions.extend(question('scan_article_check', message, where) for message, where in findings(run))
    failed = _write_data(run, scope, found, catalogue)
    coverage = _coverage(run, units, found.records, source, status)
    if failed:  # the readings are kept: a replay publishes them once the cause is fixed
        coverage.update(status='deliverables_failed', deliverables_error=failed)
    # relations that only lack their check (it failed, or the run stopped before it): not published, by page
    unchecked = Counter(
        r['provenance']['pdf_page'] for r in found.relations if r['status_reasons'] == ['relationship_not_verified']
    )
    coverage['relations_not_checked'] = [dict(pdf_page=n, relations=count) for n, count in sorted(unchecked.items())]
    if (run / OCR_CHECK).is_file():
        saved = read(run / OCR_CHECK)
        coverage['scans_checked_by_ocr'] = {k: saved[k] for k in ('status', 'pages', 'unread_by_ocr')}
    coverage['views_not_read'] = not_read  # the 3D views recorded and not read, to check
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
