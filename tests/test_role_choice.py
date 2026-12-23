"""An article's profile_role is the name the catalogue prints for it, never a class from its words."""

from cwc_catalogue.knowledge import rules
from cwc_catalogue.extraction.agent import REVIEW_RULES
from cwc_catalogue.extraction.agent import READING_RULES
from cwc_catalogue.contracts.schema import PageResult
from cwc_catalogue.extraction import agent
from cwc_catalogue.contracts import prompts

def _node(**fields):
    return dict(
        dict(
            canonical_id='entity:n1',
            kind='profile',
            label='mullion profile',
            provenance={'pdf_page': 1, 'bbox': [0, 0, 1, 1]},
        ),
        **fields,
    )

def _record(profile_id='A1', rows=(), **fields):
    tables = [
        dict(
            provenance={'pdf_page': 2, 'bbox': [0, 0, 1, 1]},
            footnotes=[],
            fields=[dict(header='Reference', value=profile_id, unit=None)]
            + [dict(header=h, value=v, unit=u) for h, v, u in row],
        )
        for row in rows
    ]
    return dict(profile_id=profile_id, table_observations=tables, measurements=[], linked=[], **fields)

def _item(record, node):
    from cwc_catalogue.postprocess.assembly import _article

    return _article(record, [node], {}, set())

def test_the_role_is_the_printed_name_and_a_table_description_does_not_classify_it():
    item = _item(_record(rows=[[('Description', 'Glass support', None)]]), _node(profile_role='Glass holder'))
    assert item['profile_role'] == 'Glass holder' and item['evidence_status'] == 'explicit'

def test_a_part_with_nothing_printed_about_it_gets_no_role_from_its_shape():
    item = _item(dict(profile_id=None, measurements=[], linked=[]), _node(profile_role=None))
    assert (item['profile_role'], item['evidence_status']) == ('other', 'visual')
    assert item['role_clarification'] == 'role not printed; drawn part read as profile'
    assert 'article id not printed' in item['missing_information'] and 'profile_role' not in item['missing_information']

def test_the_article_table_value_comes_first_and_a_drawing_value_is_a_conflict():
    drawn = dict(value=50, unit='mm', canonical_subject_id='entity:n1', provenance={'pdf_page': 1}, evidence='50')
    table = dict(value=52, unit='mm', source_header='Depth', provenance={'pdf_page': 2})
    item = _item(_record(depth=[drawn, table]), _node(profile_role='mullion'))
    assert item['depth']['value'] == 52
    assert any(c['field'] == 'depth' for c in item['conflicts'])

def test_a_fixation_point_keeps_its_role_without_a_printed_id():
    item = _item(
        dict(profile_id=None, measurements=[], linked=[]), _node(kind='fixation_point', label='fixation point')
    )
    assert item['profile_role'] == 'fixation_point'

def test_a_part_whose_name_is_printed_keeps_its_role_without_an_id():
    node = _node(label='Mullion', profile_role='mullion', evidence_status='explicit')
    item = _item(dict(profile_id=None, measurements=[], linked=[]), node)
    assert (item['profile_role'], item['evidence_status']) == ('mullion', 'explicit')
    assert 'article id not printed' in item['missing_information']

def test_no_article_type_is_read_or_reviewed():
    # bar / piece / parameter was removed (engineering decision): neither prompt nor the page schema asks for it.
    assert 'article_type' not in READING_RULES + REVIEW_RULES
    assert 'article_type' not in PageResult.model_json_schema()['$defs']['Node']['properties']

# test_classes.py

def test_page_schema_vocabularies_come_from_the_contract():
    """Structure only: prompt wording may change freely (a change to agent.py is caught by the
    checkpoint hash tests), but the page schema must offer exactly the roles and bounds of the contract."""
    page = PageResult.model_json_schema()['$defs']
    assert 'enum' not in page['Node']['properties']['profile_role']['anyOf'][0]  # the printed name, no classes
    bounds = page['Measurement']['properties']['bound']['anyOf'][0]['enum']
    assert bounds == ['exact', 'minimum', 'maximum', 'interval', 'approx']
    for name in ('READING_RULES', 'REVIEW_RULES', 'RELATION_RULES'):
        assert getattr(agent, name).strip(), name

def test_piece_layout_prompt_reads_notation_and_classes(monkeypatch):
    notation = rules.knowledge('spacing_notation')
    for key, markers in notation.items():
        if key.endswith('_markers') or key == 'symbol_examples':
            assert all(marker in agent.PIECE_LAYOUT_RULES for marker in markers)
    original = rules.knowledge
    changed = dict(notation, edge_markers=[m for m in notation['edge_markers'] if m != 'first fixing'])
    monkeypatch.setattr(rules, 'knowledge', lambda name: changed if name == 'spacing_notation' else original(name))
    assert 'first fixing' not in ''.join(prompts.render_reading_rules())

def test_no_part_classes_remain_and_the_system_parts_only_guide_the_model():
    profiles = rules.knowledge('system_profiles')
    assert set(profiles) == {'_doc', 'systems', 'view_routing'} and not hasattr(rules, 'classes')
    for system in profiles['systems'].values():  # printed wording, never a class key
        assert all('_' not in part for part in system['decided_by'] + system['typical_parts'])
    cc = profiles['systems']['CC']  # the reader names CC only; an assembly view without it is SG (export)
    assert ', '.join(cc['decided_by']) in READING_RULES and ', '.join(cc['typical_parts']) in READING_RULES

def test_piece_layout_rules_go_only_to_pages_printing_spacing_words():
    from cwc_catalogue.knowledge.numbers import names_spacing

    assert names_spacing('Toggles 300 c/c') and names_spacing('2 per side') and not names_spacing('Mullion section')

def test_a_text_that_names_no_part_is_not_the_printed_name_when_a_table_prints_one():
    """'For shadow box infill' in one table says what the part is for; 'Inner gasket' over it in another names it."""
    from cwc_catalogue.postprocess import deliverables as D
    from helpers.rows import article_row, detail_output

    def role(*labels):
        rows = [
            detail_output(page, 'table', [article_row(f'o{page}', role='other', label=label)])
            for page, label in enumerate(labels, 1)
        ]
        return D.build('C', rows)[0]['articles'][0]['printed_role']

    assert role('For shadow box infill', 'Inner gasket') == 'Inner gasket'
    assert role('Suitable for spacers', 'Reducer') == 'Reducer'  # whatever the name is
    assert role('Inner gasket', 'Glass holder') == 'Inner gasket'  # two names: the first one
    assert role('Reducer', 'Glass holder') == 'Reducer'
    assert role('For shadow box infill') == 'For shadow box infill'  # nothing else is printed
