"""From the details' rows to the published article: deliverables.build, the article table and publish, for the
rules of source order, places, joined values and questions (docs/adr/0001)."""

from cwc_catalogue.postprocess import assembly
from cwc_catalogue.postprocess import deliverables as D
from cwc_catalogue.output.article_table import build_article_table
from cwc_catalogue.output.published import publish
from helpers.rows import article_row, detail_output, ref as _ref

def _output(page, view, rows):
    return detail_output(page, view, rows)

def _row(occurrence, other=None, conflicts=(), **values):
    return article_row(occurrence, other=other, conflicts=conflicts, **values)

def _measured(occurrence, prop, value, page, rail=None, **extra):
    return dict(
        property=prop,
        value=value,
        unit=extra.pop('unit', None),
        canonical_subject_id=occurrence,
        rail=rail,
        provenance=dict(pdf_page=page),
        evidence=f'{prop} {value}',
        **extra,
    )

def _publish(outputs, measurements):
    article_db, relation_db = D.build('C', outputs)
    table = build_article_table(article_db, measurements)
    published, _, review = publish(article_db, relation_db, table)
    return article_db['articles'][0], published['articles'][0], review

def _spacing(value, page, kind, rail='top'):
    return dict(value=value, unit='mm', rail=rail, condition=None, evidence=_ref(page, kind))

def test_placements_follow_the_source_order():
    table = _output(22, 'table', [_row('o22', spacing=_spacing(300.0, 22, 'table'))])
    drawing = _output(30, 'assembly_section_2d', [_row('o30', spacing=_spacing(400.0, 30, 'detail'))])
    measured = [
        _measured('o22', 'spacing', 300, 22, 'top', unit='mm'),
        _measured('o30', 'spacing', 400, 30, 'top', unit='mm'),
    ]
    _, article, review = _publish([table, drawing], measured)
    assert article['spacing'] == 300 and [p['spacing'] for p in article['placements']] == [300]
    assert [q['category'] for q in review if q['category'] == 'conflict'] == ['conflict']
    other_table = _output(30, 'table', [_row('o30', spacing=_spacing(400.0, 30, 'table'))])
    _, article, _ = _publish([table, other_table], measured)  # one level, two pages: none
    assert article['spacing'] is None and article['placements'] == []

def test_counts_of_one_table_page_are_published_as_counts_not_a_rule():
    rows = [
        _row('o1', quantity=dict(value='2 per side', evidence=_ref(22))),
        _row('o2', quantity=dict(value='4 per transom', evidence=_ref(22))),
    ]
    _, article, _ = _publish([_output(22, 'table', rows)], [])
    assert article['quantity'] == '2 per side | 4 per transom' and 'quantity_rule' not in article['other']

def test_a_detail_conflict_at_another_place_stays_a_question():
    def edge(value, end):
        reference = dict(rail_end=end, measured_from='rail_end', offset=None)
        return dict(
            value=value, unit='mm', rail='top', condition=None, edge_reference=reference, evidence=_ref(22, 'detail')
        )

    facts = [
        dict(edge(100.0, 'x0'), property='edge_spacing', provenance=dict(pdf_page=22), occurrence_id='o1'),
        dict(edge(150.0, 'x1'), property='edge_spacing', provenance=dict(pdf_page=22), occurrence_id='o1'),
        dict(edge(160.0, 'x1'), property='edge_spacing', provenance=dict(pdf_page=22), occurrence_id='o1'),
    ]
    chosen, conflicts = assembly._pick(facts, {'o1'}, 'edge_spacing')
    assert [c['place'][3] for c in conflicts] == ['x1']  # each conflict knows its place
    row = _row('o1', edge_spacing=dict(edge(100.0, 'x0')), conflicts=conflicts)
    record = D._merge([(row, _output(22, 'assembly_section_2d', [row]))])
    assert record['edge_spacing']['value'] == 100.0
    assert [[c['value'] for c in x['claims']] for x in record['conflicts']] == [['150 mm', '160 mm']]

def test_pipeline_notes_are_asked_about_as_they_are():
    row = _row('o1', missing_information=['fastener not identified'])
    row['missing_information'] = ['color', 'fastener not identified']
    _, _, review = _publish([_output(22, 'table', [row])], [])
    assert any(q['category'] == 'unresolved' and 'fastener not identified' in q['message'] for q in review)

def test_a_joined_constraint_keeps_its_printed_limit_once():
    rows = [
        _row('o1', other={'printed_size': dict(value=5.0, unit='mm', bound='minimum', evidence=_ref(22))}),
        _row('o2', other={'printed_size': dict(value=8.0, unit='mm', evidence=_ref(22))}),
    ]
    _, article, _ = _publish([_output(22, 'table', rows)], [])
    assert article['constraint'] == 'min 5 mm | 8 mm' and 'printed_size' not in article['other']

def test_one_size_printed_by_the_table_and_the_profile_sheet_agrees_and_a_name_size_is_not_asked():
    beside = dict(value=8.0, unit='mm', evidence=[*_ref(22), *_ref(58, 'detail', '8 mm')])
    named = dict(value=9.0, unit='mm', evidence=_ref(58, 'detail', 'Inner gasket (9mm)'))
    rows = [(_row('o1', other={'printed_size': beside}), _output(22, 'table', []))]
    rows.append((_row('o2', other={'gasket_size': named}), _output(58, 'profile_2d', [])))
    article = D._merge(rows)
    D._printed_constraint(article, rows)
    # the name's 9 is no constraint and raises no question (engineer 2026-12-16)
    assert article['constraint']['value'] == 8 and article['conflicts'] == []

def test_counts_per_a_length_and_other_quantity_are_counts():
    rows = [
        _row('o1', quantity=dict(value='1 per 300 mm', evidence=_ref(22))),
        _row('o2', other={'quantity': dict(value='2', evidence=_ref(30))}),
    ]
    article, _, review = _publish([_output(22, 'table', rows[:1]), _output(30, 'table', rows[1:])], [])
    assert article['quantity'] is None  # 1 per 300 mm (p22) and 2 (p30): one level, two pages
    assert [q['message'] for q in review if q['category'] == 'conflict'] == [
        'G1: quantity: 1 per 300 mm (p22) | 2 (p30)'
    ]

def test_a_profile_shape_size_set_aside_for_its_question_still_outranks_the_name_size():
    table = dict(value=7.0, unit='mm', evidence=_ref(22, 'table', 'Size'))
    beside = dict(value=8.0, unit='mm', evidence=_ref(58, 'detail', '8'))
    named = dict(value=9.0, unit='mm', evidence=_ref(58, 'detail', 'Gasket (9mm)'))
    rows = [(_row('o1', other={'printed_size': table}), _output(22, 'table', []))]
    rows.append((_row('o2', other={'printed_size': beside, 'gasket_size': named}), _output(58, 'profile_2d', [])))
    article = D._merge(rows)
    D._printed_constraint(article, rows)
    assert article['constraint']['value'] == 7
    assert [[c['value'] for c in x['claims']] for x in article['conflicts']] == [['7 mm', '8 mm']]

def test_a_value_known_only_from_a_question_of_its_row_never_leaves_the_article_out():
    # the row prints nothing for h, and its question names the value another row prints
    claims = [dict(value='--', pages=[80]), dict(value='19', pages=[79])]
    row = _row('o1', other=dict(h=dict(value='--', evidence=_ref(80))), conflicts=[dict(field='h', claims=claims)])
    issues = []
    article_db, _ = D.build('C', [_output(80, 'table', [row])], issues)
    assert issues == [] and article_db['articles'][0]['other']['h']['value'] == '19'
