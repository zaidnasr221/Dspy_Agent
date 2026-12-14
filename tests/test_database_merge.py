from copy import deepcopy
from cwc_catalogue.postprocess import deliverables, articles
from cwc_catalogue.contracts.schema import validate_output, validate_deliverables
from helpers.contracts import detail

def test_any_article_can_have_spacing():
    value = detail()
    value['article_database'][0].update(spacing=dict(value=100, unit='mm'))
    good = validate_output(value)  # no article type: spacing is kept for any article printed with it
    adb, sdb = deliverables.build('test', [good])
    assert adb['articles'][0]['spacing']['value'] == 100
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
    assert {s['page'] for s in adb['articles'][0]['constraint']['evidence']} == {42, 43}  # a printed size

def test_headers_clean_and_aliases_collapse_without_losing_distinct_dimensions():
    assert articles.field_name('Non thermal break — Mullion acces.') == 'non_thermal_break_mullion_acces'
    assert articles.field_name('Shape: printed size or range') == 'printed_size'
    value = validate_output(detail())
    value['article_database'][0]['other'] = {
        'shape:_printed_size_or_range': dict(value='5-7', evidence=[]),
        'printed_range': dict(value='5-7', evidence=[]),
        'width': dict(value=26, unit='mm', evidence=[]),
        'height': dict(value=26, unit='mm', evidence=[]),
    }
    adb, _ = deliverables.build('test', [value])
    assert set(adb['articles'][0]['other']) == {
        'printed_size',
        'printed_width',
        'printed_height',
    }  # read by their words

def test_symbolic_depth_kept_as_length_and_reported_for_review():
    from cwc_catalogue.output.article_table import article_table_review_questions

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
    from cwc_catalogue.postprocess.conflicts import find_conflict

    pair = [(dict(value=None, bound='minimum'), 2), (dict(value=None, bound='maximum'), 2)]
    assert find_conflict('edge_spacing', pair) is None

def test_conflicts_merge_equivalent_values_and_all_source_pages():
    from cwc_catalogue.postprocess.conflicts import find_conflict, merge_conflicts
    from helpers.conflicts import conflict, texts

    assert find_conflict('size', [(dict(value='14.5mm'), 2), (dict(value=14.5, unit='MM'), 4)]) is None
    assert find_conflict('material', [(dict(value='- do -'), 2), (dict(value='Aluminium'), 4)]) is None
    lines = [
        'material: PVC (p2) | Polyamide (p2, p4)',
        'material: Polyamide (p6) | PVC (p2)',
        'material: ditto (p3) | PVC (p2)',
    ]
    merged = merge_conflicts([conflict(line) for line in lines])
    assert texts(merged) == ['material: PVC (p2) | Polyamide (p2, p4, p6)']
    assert merged == [
        dict(field='material', claims=[dict(value='PVC', pages=[2]), dict(value='Polyamide', pages=[2, 4, 6])])
    ]

def test_material_follows_the_source_order_like_every_field():
    # engineer: two pages at one source level are null with a question; the same word in two cases is one value
    first = validate_output(detail())
    first['article_database'][0]['material'] = dict(value='EPDM', evidence=[])
    second = deepcopy(first)
    second.update(page=43, detail_id='d2', assembly_database=[])
    second['article_database'][0]['material'] = dict(value='Rubber', evidence=[])
    third = deepcopy(second)
    third.update(page=44, detail_id='d3')
    third['article_database'][0]['material'] = dict(value='rubber', evidence=[])
    article = deliverables.build('test', [first, second, third])[0]['articles'][0]
    assert article['material'] is None and any(c['field'] == 'material' for c in article['conflicts'])
    same_case = deliverables.build('test', [second, third])[0]['articles'][0]
    assert same_case['material']['value'] == 'Rubber' and not same_case['conflicts']
    # a table outranks a drawing: its value is kept, and the other page is asked about
    table = deepcopy(first)
    table.update(view_type='table')
    article = deliverables.build('test', [second, table])[0]['articles'][0]
    assert article['material']['value'] == 'EPDM' and any(c['field'] == 'material' for c in article['conflicts'])
