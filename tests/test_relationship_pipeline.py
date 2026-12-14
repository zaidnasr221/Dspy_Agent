"""New pipeline pieces, offline: knowledge-driven system type, article index and cross-page linking,
explicit references, per-detail ARTICLE/ASSEMBLY outputs and JSON contracts."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from cwc_catalogue.catalogue import articles
from cwc_catalogue.document import references
from cwc_catalogue.knowledge import rules
from cwc_catalogue.contracts.contract_files import CONTRACTS, render
from cwc_catalogue.contracts.published_schema import Article
from cwc_catalogue.pipeline.agent import FacadeExtractionAgent, READING_RULES
from cwc_catalogue.contracts.schema import validate_output
from cwc_catalogue.core.storage import read
from helpers.pipeline import pdf_file
from helpers.relationships import PipelineBackend, record

ROOT = Path(__file__).resolve().parents[1]

# --- knowledge and system type ----------------------------------------------------------------

def test_the_system_type_is_the_readers_and_never_computed_from_part_names():
    # CC: a pressure plate or a cover cap in the detail (reading rules); an assembly view without one is SG (export).
    assert (
        'CC when THIS detail shows any of\n   pressure plate' in READING_RULES
        and 'the export records SG' in READING_RULES
    )
    assert not hasattr(rules, 'family') and not hasattr(rules, 'detail_system')

def test_assembly_issues():
    nodes = {
        'p': dict(kind='part', label='Pressure plate'),
        'm': dict(kind='part', label='Mullion'),
        's': dict(kind='fastener', label='screw'),
        't': dict(kind='part', label='Toggle'),
    }
    assert rules.assembly_issues(dict(predicate='fixed_to', source='p', target='m'), nodes) == [
        'fixed_without_fastener'
    ]
    assert 'fastener_id_not_a_fastener' in rules.assembly_issues(
        dict(predicate='fixed_to', source='p', target='m', fastener_id='m'), nodes
    )
    assert rules.assembly_issues(dict(predicate='fixed_to', source='p', target='m', fastener_id='s'), nodes) == []

def test_drawing_reference_conventions_are_data():
    conventions = json.loads((ROOT / 'cwc_catalogue/knowledge/catalogue_conventions.json').read_text(encoding='utf-8'))
    assert rules.DRAWING_REFERENCE_PATTERNS == tuple(conventions['drawing_reference_patterns'])
    assert 'K\\d{7}' not in (ROOT / 'cwc_catalogue/knowledge/rules.py').read_text(encoding='utf-8')
    assert 'geff' not in (ROOT / 'cwc_catalogue/contracts/schema.py').read_text(encoding='utf-8')

# --- article index and cross-page links ---------------------------------------------------------

def test_article_base_and_variant():
    assert articles.article_base('235 918-14.5') == ('235918', '14.5')
    assert articles.article_base('32374') == ('32374', None)

def test_base_id_links_to_variant_only_with_printed_size():
    db = [
        record('235918', [42], label='235918 14.5(mm)'),
        record(
            '235 918-14.5',
            [39],
            label='Isolator 14.5mm',
            depth=[dict(value=10, unit='mm', provenance=dict(pdf_page=39))],
        ),
        record('235 918-11.4', [39], label='Isolator 11.5mm'),
    ]
    index = articles.build_index(db)
    assert index['235918']['variants'] == ['235918-11.4', '235918-14.5']
    linked, issues = articles.link(deepcopy(db), index)
    assert linked[0]['link_status'] == 'linked_variant' and linked[0]['linked'][0]['article_key'] == '235918-14.5'
    assert articles.linked_facts(linked[0], index, 'depth')[0]['value'] == 10 and not issues
    assert articles.linked_id(linked[0], index) == '235 918-14.5'  # published under the variant it matches
    db[0]['occurrences'][0]['label'] = '235918'
    unresolved, issues = articles.link(deepcopy(db), index)
    assert (
        unresolved[0]['link_status'] == 'variant_unresolved' and issues[0]['category'] == 'article_variant_unresolved'
    )

def test_same_article_on_two_pages_is_linked_with_pages():
    db = [record('32374', [42, 71])]
    index = articles.build_index(db)
    assert index['32374']['seen_on'] == [42, 71]

# --- explicit references ------------------------------------------------------------------------

def ref_inputs(text, page=49, printed=None):
    prov = dict(pdf_page=page, bbox=[0, 0, 1, 1])
    details = [
        dict(canonical_id='d49', title='Cleats isometric', drawing_refs=[], provenance=prov),
        dict(
            canonical_id='d50',
            title='Section-1 cleat fixing',
            drawing_refs=[],
            provenance=dict(pdf_page=50, bbox=[0, 0, 1, 1]),
        ),
    ]
    instructions = [dict(canonical_detail_id='d49', text=text, provenance=prov)]
    index = [dict(pdf_page=n, printed_page=(printed or {}).get(n)) for n in range(1, 76)]
    return details, instructions, [], [], [], [], index

def test_references_resolve_relative_and_printed_pages():
    links = references.find(*ref_inputs('Refer next page for section-1'))
    assert links[0]['target_pages'] == [50] and links[0]['status'] == 'resolved'
    links = references.find(*ref_inputs('See page 12', printed={60: '12'}))
    assert links[0]['target_pages'] == [60]
    assert references.find(*ref_inputs('See page 300'))[0]['status'] == 'unresolved'

def test_page_headers_are_not_references():
    assert references.find(*ref_inputs('Page 1 of the catalogue')) == []

# --- contracts and metric -----------------------------------------------------------------------

def test_schema_files_are_in_sync_with_models():
    for name, model in CONTRACTS.items():
        path = ROOT / 'schemas' / f'{name}.schema.json'
        assert json.loads(path.read_text(encoding='utf-8')) == json.loads(render(model)), name

# --- end to end: mock backend, no API -----------------------------------------------------------

def test_end_to_end_detail_outputs_without_api(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    calls = []
    result = FacadeExtractionAgent(
        out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: PipelineBackend(calls)
    )(pdf_url=pdf.as_uri())
    snap = Path(result.snapshot_directory)
    outputs = read(snap / 'data/internal/detail_outputs.json')
    section = next(o for o in outputs if o['page'] == 1)
    assert validate_output(section) and (snap / 'data/internal/details').is_dir()
    assert section['system']['type'] == 'CC' and section['system']['evidence_status'] == 'visual'
    arts = {a['profile_id'] or a['label']: a for a in section['article_database']}
    assert arts['PP100']['profile_role'] == 'Pressure plate'  # as printed, never a class
    assert arts['PP100']['spacing']['value'] == 300.0 and arts['PP100']['spacing']['bound'] == 'maximum'
    # Cross-page: the pressure plate's table row on page 2 is attached with its page.
    assert arts['PP100']['other']['depth']['value'] == '11' and 2 in {s['page'] for s in arts['PP100']['sources']}
    # Callout 235918 + printed 14.5 is the variant 235 918-14.5 of page 2 (its ID), not 11.4.
    iso = arts['235 918-14.5']
    assert any('235918-14.5' in (s['text'] or '') for s in iso['sources'])
    screw = arts['screw']
    assert screw['edge_spacing']['printed_value'] == 50 and screw['edge_spacing']['value'] == 45
    assert screw['edge_spacing']['offset_applied'] == 'subtracted' and screw['evidence_status'] == 'visual'
    fixed = next(a for a in section['assembly_database'] if a['relation'] == 'fixed')
    assert fixed['fastener_assigned']['type'] == 'screw'
    assert fixed['fastener_assigned']['passes_through'] == ['PP100', '235 918-14.5']
    assert fixed['fastener_assigned']['engages_in'] == 'TR300'
    assert {p['article'] for p in fixed['participants']} == {'PP100', 'TR300'}
    assert all(a['fastener_assigned'] is None for a in section['assembly_database'] if a['relation'] != 'fixed')
    # the glass prints no number: its clamp is never verified or published
    # 'clamped' has an unnumbered part beside a numbered one: it is verified and kept.
    assert {a['relation'] for a in section['assembly_database']} == {'fixed', 'insertion', 'clamped'}
    links = read(snap / 'data/internal/reference_links.json')
    assert any(l['target_pages'] == [2] and l['status'] == 'resolved' for l in links)
    index = read(snap / 'data/internal/article_index.json')
    assert index['235918']['variants'] == ['235918-11.4', '235918-14.5']

    # Replay rebuilds the same outputs without any backend.
    def forbidden(*_):
        raise AssertionError('replay used a backend')

    replay = FacadeExtractionAgent(out=tmp_path / 'replay', reuse=snap, replay=True, backend_factory=forbidden)(
        pdf_url=pdf.as_uri()
    )
    assert read(Path(replay.snapshot_directory) / 'data/internal/detail_outputs.json') == outputs

def test_schemas_folder_has_only_the_published_contracts():
    assert sorted(p.name for p in (ROOT / 'schemas').glob('*.schema.json')) == sorted(
        f'{n}.schema.json' for n in CONTRACTS
    )

def test_prompts_carry_the_output_contract():
    from cwc_catalogue.pipeline.agent import RELATION_RULES, REVIEW_RULES

    for word in (
        'system_type',
        'cover cap',
        'profile_role',
        'relation_clarification',
        'passes_through',
        'engages_in',
        'edge_reference',
        'FIXINGS',
        'page_kind',
        'Never measure',
    ):
        assert word in READING_RULES, word
    for word in ('system_type', 'profile_role', 'edge_spacing', 'engages'):
        assert word in REVIEW_RULES, word
    assert 'leader line' in RELATION_RULES and 'fastener path' in RELATION_RULES
    for prompt in (READING_RULES, REVIEW_RULES, RELATION_RULES):
        assert 'ALUPCO' not in prompt and 'Technal' not in prompt and 'K\\d{7}' not in prompt

def test_fixed_to_with_fastener_is_one_fixing_relationship():
    from cwc_catalogue.output.relationship_status import relationship_status

    nodes = dict(p=dict(kind='part', label='Pressure plate'), t=dict(kind='part', label='Transom'))
    rel = dict(
        source='p',
        predicate='fixed_to',
        target='t',
        basis='drawing_reading',
        evidence='screw drawn',
        bbox=[0.1, 0.1, 0.2, 0.2],
        fastener_id='p',
    )
    assert 'fastener_is_an_endpoint_of_its_own_fixing' in relationship_status(rel, nodes['p'], nodes['t'], False)[1]

def test_output_folder_has_only_the_needed_files(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: PipelineBackend([]))(
        pdf_url=pdf.as_uri()
    )
    data = Path(result.snapshot_directory) / 'data'
    names = {p.name for p in data.iterdir() if p.is_file()}
    # Only the deliverables and the open questions sit in data/; the rest is intermediate.
    assert names == {'article_db.json', 'relation_db.json', 'questions.json', 'references.json'}
    internal = {p.name for p in (data / 'internal').iterdir() if p.is_file()}
    assert {'detail_outputs.json', 'catalogue_articles.json', 'article_table.json', 'article_index.json'} <= internal
    assert not [n for n in internal if n.endswith(('.csv', '.parquet'))]
    for dropped in (
        'drawing_instances',
        'connections',
        'machining_features',
        'tools',
        'consumables',
        'source_text',
        'source_crops',
        'reference_index',
        'conflicts',
        'cross_document_links',
    ):
        assert f'{dropped}.json' not in internal
    assert (data / 'internal' / 'details').is_dir()

# --- classification-process deliverables ---------------------------------------------------------

def test_catalogue_deliverables_follow_the_process(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: PipelineBackend([]))(
        pdf_url=pdf.as_uri()
    )
    data = Path(result.snapshot_directory) / 'data'
    published = read(data / 'article_db.json')['articles']
    assert list(published[0]) == list(Article.model_fields)
    assert {a['profile_id'] for a in published} >= {'PP100', 'CC200', '235 918-14.5'}
    # The process rules, on the full records the deliverables are projected from.
    article_db = read(data / 'internal/catalogue_articles.json')
    assembly_db = read(data / 'internal/catalogue_assemblies.json')
    ids = [a['profile_id'] for a in article_db['articles'] if a['profile_id']]
    assert len(ids) == len(set(ids)) and {'PP100', 'CC200', '235 918-14.5'} <= set(ids)
    by_id = {a['profile_id'] or a['label']: a for a in article_db['articles']}
    assert by_id['screw']['edge_spacing']['value'] == 45 and by_id['screw']['depth']['value'] == 10  # 2 x |-5|
    assert {a['relation'] for a in assembly_db['assemblies']} <= {
        'clamped',
        'bonded',
        'fixed',
        'supported',
        'movement',
        'insertion',
        'other',
    }
    fixed = [a for a in assembly_db['assemblies'] if a['relation'] == 'fixed']
    assert fixed and all(a['fastener_assigned']['type'] == 'screw' for a in fixed)
    assert all(a['fastener_assigned'] is None for a in assembly_db['assemblies'] if a['relation'] != 'fixed')
    assert all(p['article'] in by_id for a in assembly_db['assemblies'] for p in a['participants'])

def test_relations_on_a_profile_drawing_are_an_assembly(tmp_path):
    """A profile drawing shows the article with the parts fitted to it (a cleat inside, a gasket on it): its
    verified relations go to the Assembly DB like those of a section; its parts still feed the Article DB."""

    class ProfileBackend(PipelineBackend):
        def execute(self, task, prompt, schema, folder):
            reply = super().execute(task, prompt, schema, folder)
            if task == 'extraction' and reply['output']['extraction']['pdf_page'] == 1:
                reply['output']['extraction']['details'][0]['view_type'] = 'profile_2d'
            return reply

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: ProfileBackend([]))(
        pdf_url=pdf.as_uri()
    )
    data = Path(result.snapshot_directory) / 'data'
    section = next(o for o in read(data / 'internal' / 'detail_outputs.json') if o['page'] == 1)
    assert section['view_type'] == 'profile_2d' and section['assembly_database'] and section['article_database']
    assert not any('is not an assembly' in u for u in section['unresolved'])
    assert any(d['page'] == 1 and d['relations'] for d in read(data / 'relation_db.json')['details'])

def test_a_table_publishes_only_the_relations_it_prints(tmp_path):
    """A table feeds the Article DB; a relation it prints (a row pairing parts, 'used with') is published too,
    one read from its drawing is not."""

    class TableBackend(PipelineBackend):
        def execute(self, task, prompt, schema, folder):
            reply = super().execute(task, prompt, schema, folder)
            if task == 'extraction' and reply['output']['extraction']['pdf_page'] == 1:
                page = reply['output']['extraction']
                page['details'][0]['view_type'] = 'table'
                page['relations'][0]['basis'] = 'explicit_text'
            return reply

    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: TableBackend([]))(
        pdf_url=pdf.as_uri()
    )
    section = next(
        o for o in read(Path(result.snapshot_directory) / 'data/internal/detail_outputs.json') if o['page'] == 1
    )
    assert [a['assembly_id'] for a in section['assembly_database']] == ['r1']
    assert any('is not an assembly' in u for u in section['unresolved'])  # the drawn ones stay out

def test_views_feed_the_article_or_the_assembly_db():
    assert rules.view_feeds('profile_2d') == 'article' and rules.view_feeds('assembly_isometric') == 'assembly'

def test_deliverables_keep_spacing_on_any_article_and_reject_fastener_on_non_fixed():
    from cwc_catalogue.contracts.schema import validate_deliverables

    art = dict(
        profile_id='A',
        profile_role='mullion',
        evidence_status='explicit',
        occurrences=[dict(page=1, detail_id='d')],
        spacing=dict(value=300, unit='mm'),
    )
    validate_deliverables(dict(catalogue='c', articles=[art]), dict(catalogue='c', assemblies=[]))
    asm = dict(
        assembly_id='a',
        detail_id='d',
        page=1,
        relation='clamped',
        catalogue='c',
        evidence=[dict(page=1, kind='detail')],
        evidence_status='explicit',
        participants=[dict(article='A', role='x'), dict(article='A', role='y')],
        fastener_assigned=dict(article_id=None, type='screw'),
    )
    with pytest.raises(ValueError, match="only allowed when relation is 'fixed'"):
        validate_deliverables(dict(catalogue='c', articles=[art]), dict(catalogue='c', assemblies=[asm]))

def test_tools_read_old_and_new_result_layouts(tmp_path):
    from cwc_catalogue.core.storage import dump, intermediate

    old, new = tmp_path / 'old', tmp_path / 'new'
    dump(old / 'data/detail_outputs.json', [])
    dump(new / 'data/internal/detail_outputs.json', [])
    assert intermediate(old, 'detail_outputs') == old / 'data/detail_outputs.json'
    assert intermediate(new, 'detail_outputs') == new / 'data/internal/detail_outputs.json'

def test_an_error_on_a_relation_with_no_numbered_part_does_not_stop_the_document():
    from cwc_catalogue.output.relationship_status import unresolved_errors

    nodes = {'a': dict(article_id=None, kind='glass'), 'b': dict(article_id=None, kind='tape')}
    relations = [dict(source='b', predicate='bonded_to', target='a', bbox=[0, 0, 1, 1])]
    finding = dict(severity='error', message='Relationship r1: a bond is not shown.', bbox=[0, 0, 1, 1])
    assert unresolved_errors([finding], relations, nodes, {}) == []
    nodes['a'] = dict(article_id='32477', kind='profile')  # one numbered part: the relation can be published
    assert unresolved_errors([finding], relations, nodes, {}) == [finding]

def test_only_relations_with_a_numbered_part_are_sent_for_verification():
    from cwc_catalogue.pipeline.agent import FacadeExtractionAgent

    box = [0.1, 0.1, 0.2, 0.2]
    node = dict(detail_id='d', kind='profile', label='x', material=None, quantity=None, callout=None, bbox=box)
    nodes = [
        dict(node, id='a', article_id='32477'),
        dict(node, id='b', article_id='32496'),
        dict(node, id='g', article_id=None, kind='glass'),
        dict(node, id='h', article_id=None, kind='glass'),
    ]
    rel = dict(predicate='inserted_into', basis='drawing_reading', condition=None, bbox=box, evidence='seen')
    relations = [
        dict(rel, source='a', target='b'),
        dict(rel, source='g', target='b'),
        dict(rel, source='g', target='h'),
    ]
    record = dict(extraction=dict(nodes=nodes, relations=relations), unit=dict(bbox=[0, 0, 1, 1]))
    sent = FacadeExtractionAgent.candidate_relations(None, record)
    assert [(r['source'], r['target']) for _, r in sent] == [('a', 'b'), ('g', 'b')]
