from cwc_catalogue.postprocess.source_order import DRAWING, PROFILE_SHEET, TABLE, fact_level, output_level, page_levels

def test_one_source_order_at_each_granularity():
    # rule 2.1: a table, then a profile sheet, then a drawing - for a fact, a detail output and a page
    assert fact_level(dict(source_header='Depth')) == TABLE
    assert fact_level(dict(occurrence_id='o1'), sheets={'o1'}) == PROFILE_SHEET
    assert fact_level(dict(canonical_subject_id='o2', occurrence_id='o1'), sheets={'o1'}) == DRAWING
    assert output_level(dict(view_type='table')) == TABLE
    assert output_level(dict(view_type='profile_2d')) == output_level(dict(profile_sheet=True)) == PROFILE_SHEET
    assert output_level(dict(view_type='section')) == DRAWING
    outputs = [dict(page=3, view_type='section'), dict(page=3, view_type='table'), dict(page=5, view_type='plan')]
    assert page_levels(outputs) == {3: TABLE, 5: DRAWING}
