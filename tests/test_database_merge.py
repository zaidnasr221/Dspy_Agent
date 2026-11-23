from copy import deepcopy
import pytest
from facade_dspy.catalogue import deliverables, articles
from facade_dspy.contracts.schema import validate_output, validate_deliverables
from helpers.contracts import detail


def test_unknown_fwr_cannot_have_core_spacing():
    value = detail()
    value['article_database'][0].update(article_type=None, spacing=dict(value=100, unit='mm'))
    with pytest.raises(ValueError, match='pieces'):
        validate_output(value)
    good = validate_output(detail())
    adb, sdb = deliverables.build('test', [good])
    adb['articles'][0].update(article_type=None, spacing=dict(value=100, unit='mm'))
    with pytest.raises(ValueError, match='pieces'):
        validate_deliverables(adb, sdb)


def test_same_number_different_bound_is_a_conflict_and_equal_facts_keep_sources():
    first = validate_output(detail())
    first['article_database'][0]['depth'] = dict(
        value=50, unit='mm', bound='maximum', evidence=[dict(page=42, kind='text', text='max 50')]
    )
    second = deepcopy(first)
    second.update(page=43, detail_id='d2', assembly_database=[])
    second['article_database'][0]['depth'].update(bound='exact', evidence=[dict(page=43, kind='text', text='50')])
    adb, _ = deliverables.build('test', [first, second])
    assert adb['articles'][0]['conflicts']
    second['article_database'][0]['depth']['bound'] = 'maximum'
    adb, _ = deliverables.build('test', [first, second])
    assert {s['page'] for s in adb['articles'][0]['depth']['evidence']} == {42, 43}


def test_headers_clean_and_aliases_collapse_without_losing_distinct_dimensions():
    assert articles._field_name('Non thermal break — Mullion acces.') == 'non_thermal_break_mullion_acces'
    assert articles._field_name('Shape: printed size or range') == 'printed_size'
    value = validate_output(detail())
    value['article_database'][0]['other'] = {
        'shape:_printed_size_or_range': dict(value='5-7', evidence=[]),
        'printed_range': dict(value='5-7', evidence=[]),
        'width': dict(value=26, unit='mm', evidence=[]),
        'height': dict(value=26, unit='mm', evidence=[]),
    }
    adb, _ = deliverables.build('test', [value])
    assert set(adb['articles'][0]['other']) == {'printed_size', 'width', 'height'}


def test_symbolic_depth_kept_as_length_and_reported_for_review():
    from facade_dspy.output.article_table import article_table_review_questions

    output = validate_output(detail())
    part = output['article_database'][0]
    part['depth'] = dict(value='d - 115', evidence=[])
    adb, _ = deliverables.build('test', [output])
    merged = adb['articles'][0]
    assert merged['depth'] is None
    assert merged['other']['length_rule']['value'] == 'd - 115'
    assert 'length' not in merged['other']
    assert any(q['category'] == 'symbolic_depth_is_length' for q in article_table_review_questions([output], [], ()))


def test_unresolved_measurements_do_not_conflict():
    from facade_dspy.catalogue.conflicts import conflict_text

    assert conflict_text(dict(value=None, bound='minimum'), dict(value=None, bound='maximum'), 2, 2) is None


def test_conflicts_merge_equivalent_values_and_all_source_pages():
    from facade_dspy.catalogue.conflicts import claim_conflict, consolidate_conflicts

    assert claim_conflict([(dict(value='14.5mm'), 2), (dict(value=14.5, unit='MM'), 4)]) is None
    assert claim_conflict([(dict(value='- do -'), 2), (dict(value='Aluminium'), 4)]) is None
    assert consolidate_conflicts(
        [
            'material: PVC (p2) | Polyamide (p2, p4)',
            'material: Polyamide (p6) | PVC (p2)',
            'material: ditto (p3) | PVC (p2)',
        ]
    ) == ['material: PVC (p2) | Polyamide (p2, p4, p6)']


def test_one_type_per_article_from_the_strongest_source_and_spacing_on_a_non_piece_never_empties_the_db():
    table = validate_output(detail())
    table.update(view_type='table')
    table['article_database'][0].update(article_type='bar')
    drawn = deepcopy(table)
    drawn.update(page=43, detail_id='d2', view_type='assembly_section_2d', assembly_database=[])
    drawn['article_database'][0].update(article_type='piece')
    adb, _ = deliverables.build('test', [table, drawn])  # the table decides: no conflict
    assert adb['articles'][0]['article_type'] == 'bar' and not adb['articles'][0]['conflicts']
    drawn['article_database'][0].update(spacing=dict(value=300, unit='mm', evidence=[]))
    adb, _ = deliverables.build('test', [table, drawn])  # placed at intervals: a piece
    assert adb['articles'][0]['article_type'] == 'piece'
    table['view_type'] = drawn['view_type']
    table['article_database'][0].update(article_type='parameter')
    drawn['article_database'][0].update(article_type='bar')
    adb, _ = deliverables.build('test', [table, drawn])  # types disagree: the spacing is kept, nothing fails
    article = adb['articles'][0]
    assert article['article_type'] is None and article['spacing'] is None and article['other']['spacing']
    assert any(c.startswith('spacing: printed') for c in article['conflicts'])


def test_material_and_finish_keep_every_printed_wording_without_a_conflict():
    first = validate_output(detail())
    first['article_database'][0]['material'] = dict(value='EPDM', evidence=[])
    second = deepcopy(first)
    second.update(page=43, detail_id='d2', assembly_database=[])
    second['article_database'][0]['material'] = dict(value='Rubber', evidence=[])
    third = deepcopy(second)
    third.update(page=44, detail_id='d3')
    third['article_database'][0]['material'] = dict(value='rubber', evidence=[])
    article = deliverables.build('test', [first, second, third])[0]['articles'][0]
    assert article['material']['value'] == 'EPDM | Rubber' and not article['conflicts']
