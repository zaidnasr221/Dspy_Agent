"""Profile sheets: a page that draws one article alone (profile_2d) with its name, size and weight is read
second only to the article's table, before the drawings the article appears in. Any catalogue."""

from cwc_catalogue.postprocess.assembly import _pick
from cwc_catalogue.postprocess.merge import _merge
from cwc_catalogue.postprocess.names import printed_name

def fact(value, subject, table=False):
    return dict(
        value=value,
        unit='mm',
        canonical_subject_id=subject,
        provenance=dict(pdf_page=1),
        **({'source_header': 'Size'} if table else {}),
    )

def test_an_article_value_comes_from_its_table_then_its_profile_sheet_then_the_drawing():
    drawing, sheet = fact(30, 'occ:drawing'), fact(20, 'occ:sheet')
    chosen, conflicts = _pick([drawing, sheet], {'occ:drawing'}, 'width', table_first=True, sheets={'occ:sheet'})
    assert chosen['value'] == 20 and conflicts  # the sheet's value; the drawing's other value is a conflict
    table = fact(10, 'occ:table', table=True)
    chosen, _ = _pick([drawing, sheet, table], {'occ:drawing'}, 'width', table_first=True, sheets={'occ:sheet'})
    assert chosen['value'] == 10
    # Installation values (spacing, quantity ...) belong to the detail: no source order there.
    chosen, _ = _pick([sheet, drawing], {'occ:drawing'}, 'spacing', table_first=False, sheets={'occ:sheet'})
    assert chosen['value'] == 30

def test_a_size_alone_is_not_a_printed_name():
    assert printed_name(dict(profile_id='X1', label='X1 9 mm')) is None
    assert printed_name(dict(profile_id='X1', label='9mm Inner gasket')) == '9mm Inner gasket'
    assert printed_name(dict(profile_id='X1', label='Transom X1')) == 'Transom'

def row(label, status='explicit'):
    return dict(
        profile_id='X1',
        profile_role='gasket',
        label=label,
        evidence_status=status,
        occurrence_id=label,
        conflicts=[],
        other={},
        sources=[],
        missing_information=[],
    )

def output(view_type, page):
    return dict(page=page, detail_id=f'd{page}', view_type=view_type, title=None)

def test_the_name_comes_from_the_table_then_the_profile_sheet_then_the_drawing():
    drawing = (row('Drawn gasket X1'), output('assembly_section_2d', 3))
    sheet = (row('9mm Inner gasket'), output('profile_2d', 2))
    table = (row('X1 9 mm'), output('table', 1))  # prints only a size: not a name
    assert _merge([drawing, sheet, table])['label'] == '9mm Inner gasket'
    named_table = (row('Inner gasket X1'), output('table', 1))
    assert _merge([drawing, sheet, named_table])['label'] == 'Inner gasket X1'
    assert _merge([drawing])['label'] == 'Drawn gasket X1'

def test_any_drawing_on_a_page_of_profile_drawings_is_a_profile_sheet():
    drawing = (row('Drawn gasket X1'), output('assembly_section_2d', 3))
    on_profiles_page = (row('Inner gasket X1'), dict(output('assembly_section_2d', 2), profile_sheet=True))
    assert _merge([drawing, on_profiles_page])['label'] == 'Inner gasket X1'

def test_the_notes_of_an_article_add_up_whatever_page_prints_them():
    def noted(name, text, page):
        other = {name: dict(value=text, evidence=[dict(page=page, kind='detail')])}
        return dict(row('Gasket X1'), other=other), output('assembly_section_2d', page)

    merged = _merge(
        [noted('note', 'cut to size', 1), noted('note', 'only for coating', 2), noted('note', 'Cut to size', 3)]
    )
    assert merged['other']['note']['value'] == 'cut to size | only for coating' and merged['conflicts'] == []
    merged = _merge([noted('hardness', '55 Shore', 1), noted('hardness', '70 Shore', 2)])  # a value: still a question
    assert 'hardness' not in merged['other'] and [c['field'] for c in merged['conflicts']] == ['hardness']
