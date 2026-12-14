"""Values the whole-code review found published wrong: rails of counts and other values, stated depths, limits
printed in a size's text, counts passed on from points, spaced and marked article numbers, lengths in other."""

from cwc_catalogue.postprocess import articles, assembly, deliverables
from cwc_catalogue.postprocess.catalogue_databases import article_fields
from cwc_catalogue.contracts.schema import ArticleRecord
from cwc_catalogue.knowledge import rules
from cwc_catalogue.output.units import in_mm
from helpers.rows import article_row, ref, sized

OCCURRENCE = dict(
    id='n1',
    canonical_id='o1',
    article_id='G1',
    label='G1',
    callout='G1',
    kind='gasket',
    profile_role='gasket',
    provenance=dict(pdf_page=30, bbox=[0, 0, 1, 1]),
    canonical_detail_id='d30',
    evidence_status='explicit',
)

def _merged(prop, values, unit=None):
    """One detail printing the values for one rail of a part, merged as in the deliverables."""
    found = [
        dict(
            property=prop,
            value=v,
            unit=unit,
            rail='top',
            canonical_subject_id='o1',
            occurrence_id='o1',
            bound=None,
            provenance=dict(pdf_page=30, bbox=[0, 0, 1, 1]),
            evidence=str(v),
            condition=None,
            datum=None,
        )
        for v in values
    ]
    record = dict(
        profile_id='G1',
        record_id='r1',
        occurrences=[OCCURRENCE],
        table_observations=[],
        measurements=found,
        profile_geometry=[],
        **article_fields([OCCURRENCE], found, []),
    )
    index = articles.build_index([record])
    articles.link([record], index)
    row = ArticleRecord.model_validate(assembly._article(record, [OCCURRENCE], index, set())).model_dump()
    return deliverables._merge([(row, dict(page=30, view_type='section', detail_id='d30', title='t'))])

def test_counts_and_other_values_of_one_rail_on_one_page_are_all_kept():
    for prop, unit in (('quantity', None), ('length', 'mm')):
        merged = _merged(prop, [2.0, 4.0] if prop == 'quantity' else [50.0, 60.0], unit)
        value = merged.get(prop) or merged['other'].get(prop)
        assert ' | ' in str(value['value']) and merged['conflicts'] == []

def _profile(page):
    return dict(page=page, view_type='profile_2d', detail_id=f'p{page}', title='t')

def test_a_stated_depth_is_never_replaced_by_the_offset_nor_moved_to_the_constraint():
    def depth(value, page):
        return dict(value=value, unit='mm', evidence=ref(page, 'detail', f'Depth {value} mm'))

    edge = dict(
        value=100.0,
        unit='mm',
        rail='top',
        condition=None,
        datum=None,
        bound=None,
        evidence=ref(20, 'detail', '100'),
        edge_reference=dict(rail_end='x0', measured_from='dimension_line', offset=15.0, offset_unit='mm'),
    )
    rows = [
        (article_row('a', depth=depth(50.0, 10)), _profile(10)),
        (article_row('b', depth=depth(60.0, 11)), _profile(11)),
        (article_row('c', edge_spacing=edge), dict(page=20, view_type='section', detail_id='s20', title='t')),
    ]
    article = deliverables._merge(rows)
    deliverables._printed_constraint(article, rows)
    deliverables._offset_depth(article, rows)
    assert article['depth'] is None  # the two stated depths disagree: the question decides, not the offset
    rows = [
        (article_row('a', depth=depth(50.0, 10)), _profile(10)),
        (article_row('b', depth=depth(60.0, 10)), dict(_profile(10), detail_id='p10b')),
    ]
    article = deliverables._merge(rows)
    deliverables._printed_constraint(article, rows)
    assert article['depth'] is not None and not article.get('constraint')

def test_a_limit_printed_in_a_size_is_kept_in_the_constraint():
    table = [({}, dict(page=5, view_type='table', detail_id='t5', title='t'))]
    article = sized({'printed_size': dict(value='max 300 mm', unit=None, evidence=ref(5))})
    deliverables._printed_constraint(article, table)
    assert article['constraint']['bound'] == 'maximum'

def test_spaced_and_marked_article_numbers_are_read_whole():
    assert rules.literal_article('32 466') and rules.table_articles('12 345 678')[0] == ['12 345 678']
    assert rules.table_articles('A100*, A101')[0] == ['A100*', 'A101'] and not rules.literal_article('1 200')

def test_lengths_in_other_printing_their_own_unit_or_a_range_are_in_mm():
    assert in_mm('length', dict(value='6 m'), 'mm')['value'] == 6000
    assert in_mm('thickness', dict(value='12-15', unit='cm'), 'mm')['value'] == [120, 150]
    assert in_mm('length', dict(value='L - 92'), 'mm')['value'] == 'L - 92'
