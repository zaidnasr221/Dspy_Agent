"""Output-side scope and wording rules (knowledge/scope_rules.json): no page is re-read for these."""

from copy import deepcopy
from facade_dspy.catalogue import deliverables
from facade_dspy.catalogue.conflicts import consolidate_conflicts
from facade_dspy.catalogue.scope import parse_count, is_quantity_rule, non_curtain_wall, is_tool, canonical_material
from facade_dspy.contracts.schema import validate_output
from facade_dspy.output.export import tidy_questions
from helpers.contracts import detail


def test_count_text_parsing():
    assert parse_count('2 per transom') == (2, None, 'transom')
    assert parse_count('4 per shadow box frame') == (4, None, 'shadow box frame')
    assert parse_count('minimum 2 per side') == (2, 'minimum', 'side')
    assert parse_count('two per side') == (2, None, 'side')
    assert parse_count('2 pieces') == (2, None, None)
    assert parse_count('3 nos./panel') == (3, None, 'panel')
    assert parse_count('12.5 mm') is None and parse_count('2 x M6') is None
    assert is_quantity_rule('As per toggle distribution') and not is_quantity_rule('2 per panel')


def test_count_text_becomes_quantity_and_rule_text_becomes_quantity_rule():
    value = validate_output(detail())
    value['article_database'][0]['other'] = {
        'quantity': dict(value='2 per transom', evidence=[dict(page=1, kind='table', text='Quantity')])
    }
    adb, _ = deliverables.build('test', [value])
    article = adb['articles'][0]
    assert article['quantity']['value'] == 2 and article['quantity']['per'] == 'transom'
    assert 'quantity' not in article['other'] and 'quantity' not in article['missing_information']
    value['article_database'][0]['other'] = {'quantity': dict(value='As per grids', evidence=[])}
    article = deliverables.build('test', [value])[0]['articles'][0]
    assert article['other']['quantity_rule']['value'] == 'As per grids' and 'quantity' not in article['other']


def test_wording_variants_are_not_conflicts():
    assert consolidate_conflicts(['quantity: 2 (p25) | 2 pieces (p67)']) == []
    assert consolidate_conflicts(['material: stainless (p57) | stainless steel (p58)']) == []
    assert consolidate_conflicts(['material: EPDM (p49) | rubber (p53)']) == ['material: EPDM (p49) | rubber (p53)']


def test_spaced_article_number_joins_the_printed_compact_one():
    first = validate_output(detail())
    second = deepcopy(first)
    second.update(page=2, detail_id='d2', assembly_database=[])
    compact = first['article_database'][0]['profile_id']
    spaced = compact[:2] + ' ' + compact[2:]
    second['article_database'][0]['profile_id'] = spaced
    adb, _ = deliverables.build('test', [first, second])
    ids = [a['profile_id'] for a in adb['articles'] if a['profile_id']]
    assert spaced not in ids and ids.count(compact) == 1


def test_door_and_window_details_are_other_unless_seen_in_curtain_wall():
    curtain = validate_output(detail())
    vent = deepcopy(curtain)
    vent.update(page=2, detail_id='d2', title='Top-hung vent corner', assembly_database=[])
    role = curtain['article_database'][0]['profile_role']
    article = deliverables.build('test', [vent])[0]['articles'][0]
    assert article['profile_role'] == 'other' and article['other']['scope']['value'] == 'non_curtain_wall'
    assert article['other']['model_role']['value'] == role
    article = deliverables.build('test', [curtain, vent])[0]['articles'][0]
    assert article['profile_role'] == role and 'scope' not in article['other']
    assert non_curtain_wall('Pxi open out door') and not non_curtain_wall('Mullion arrangement')
    assert non_curtain_wall('Machining for locking wedge on upper transom')
    assert deliverables.out_of_scope_ids([vent]) >= {vent['detail_id']} and not deliverables.out_of_scope_ids([curtain])
    assert is_tool('Sealant gun') and not is_tool('screw')
    assert canonical_material('Inox') == 'stainless steel'


def test_questions_drop_boilerplate_and_duplicates_and_sort_by_page():
    p = lambda n: dict(pdf_page=n)
    questions = [
        dict(
            category='source_or_model_question',
            message='Proposal for engineering review, not approved fact.',
            provenance=p(3),
        ),
        dict(category='x', message='same', provenance=p(9)),
        dict(category='x', message='same', provenance=p(9)),
        dict(category='a', message='first', provenance=p(2)),
    ]
    kept, notes = tidy_questions(questions)
    assert [q['message'] for q in kept] == ['first', 'same'] and len(notes) == 1


def test_empty_unknown_reply_keys_are_dropped_but_valued_ones_still_fail():
    import pytest
    from pydantic import BaseModel, ConfigDict, ValidationError
    from facade_dspy.extraction.dspy_steps import drop_empty_extra_keys

    class Node(BaseModel):
        model_config = ConfigDict(extra='forbid')
        id: str

    class Reply(BaseModel):
        model_config = ConfigDict(extra='forbid')
        nodes: list[Node]

    cleaned = drop_empty_extra_keys(Reply, {'nodes': [{'id': 'n1'}, {'id': 'n2', 'surprise': None}]})
    assert Reply.model_validate(cleaned).nodes[1].id == 'n2'
    with pytest.raises(ValidationError):
        Reply.model_validate(drop_empty_extra_keys(Reply, {'nodes': [{'id': 'n1', 'surprise': 'value'}]}))


def test_symbol_definitions_come_from_used_and_referenced_pages_verbatim():
    from facade_dspy.output.article_table import symbol_definitions

    rows = [dict(spacing_rule='d', spacing_span_rule='n.d', edge_spacing_rule=None, pages=[23])]
    links = [dict(from_page=23, target_pages=[10], status='resolved')]
    p = lambda n, t: dict(text=t, provenance=dict(pdf_page=n))
    spans = [
        p(10, 'The maximum distance between holders is noted d, defined by the shortest glass side'),
        p(10, 'P = F / (d . x / 2)'),
        p(10, 'F is the maximum load per holder'),
        p(10, 'd = 250mm'),
        p(10, 'd = 300mm'),
        p(11, 'd = 999mm'),
        p(23, 'L=120mm (d see page 8)'),
    ]
    [item] = symbol_definitions(rows, links, spans)
    assert item['symbol'] == 'd' and item['defined_on_pages'] == [10]
    assert item['printed_values'] == ['d = 250mm', 'd = 300mm']  # page 11 is neither used nor referenced
    assert item['formulas'] == ['P = F / (d . x / 2)'] and item['related_notes'] == ['F is the maximum load per holder']
    assert 'n' not in [entry['symbol'] for entry in symbol_definitions(rows, links, spans)]


def test_numbered_article_never_keeps_the_infill_role():
    first = validate_output(detail())
    glass = deepcopy(first)
    glass.update(page=2, detail_id='d2', assembly_database=[])
    numbered = first['article_database'][1]
    glass['article_database'][1]['profile_role'] = 'glass'
    # Read as a part elsewhere: that role wins, even when the glass reading comes first.
    article = next(
        a
        for a in deliverables.build('test', [glass, first])[0]['articles']
        if a['profile_id'] == numbered['profile_id']
    )
    assert article['profile_role'] == numbered['profile_role']
    assert article['other']['model_role']['value'] == 'glass'
    assert not [c for c in article['conflicts'] if c.startswith('profile_role:')]
    # Only ever read as the infill: 'other' and an open question for the engineer.
    adb = deliverables.build('test', [glass])[0]
    article = next(a for a in adb['articles'] if a['profile_id'] == numbered['profile_id'])
    assert article['profile_role'] == 'other' and 'glass' in article['role_clarification']
    questions = deliverables.numbered_role_questions(adb)
    assert [q['category'] for q in questions] == ['numbered_article_role']
    assert numbered['profile_id'] in questions[0]['message'] and questions[0]['provenance']['pdf_page'] == 2
    # Unnumbered glass stays glass.
    pane = deepcopy(first)
    pane['article_database'][2].update(profile_role='glass', article_type='parameter', label='glass')
    article = next(a for a in deliverables.build('test', [pane])[0]['articles'] if a['label'] == 'glass')
    assert article['profile_role'] == 'glass' and 'model_role' not in article['other']


def test_a_part_with_no_class_shows_its_printed_name_as_its_role():
    """It stays 'other' while no name is printed, and when its name is a known class (a rule made it
    'other' on purpose: out of scope, numbered infill...), so it never looks classified."""
    db = dict(
        articles=[
            dict(profile_id='411406', profile_role='other', label='Reducer (411406)', role_clarification='accessory'),
            dict(profile_id='LA024', profile_role='other', label='IGU Insert (LA024), L=120mm'),
            dict(profile_id='JM132', profile_role='other', label='JM132'),
            dict(profile_id=None, profile_role='other', label='glass', role_clarification='role not printed; glass'),
            dict(profile_id='17804', profile_role='other', label='cleat 17804'),
            dict(profile_id='LA025', profile_role='toggle', label='IGU Toggle (LA025)'),
        ]
    )
    table = dict(
        articles=[dict(profile_id='411406', profile_role='other'), dict(profile_id='17804', profile_role='other')]
    )
    review = dict(articles=[dict(profile_id='LA024', profile_role='other')])
    deliverables.name_unclassed_parts(db, table, review)
    assert [a['profile_role'] for a in db['articles']] == ['Reducer', 'IGU Insert', 'other', 'other', 'other', 'toggle']
    assert [r['profile_role'] for r in table['articles']] == ['Reducer', 'other']
    assert review['articles'][0]['profile_role'] == 'IGU Insert'
