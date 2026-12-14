"""3D views recorded and not read, checked against the PDF's lines (document/views.py)."""

import pymupdf

def _pdf(path, slanted):
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    for i in range(10):  # a flat drawing: horizontal and vertical lines
        page.draw_line((10, 10 + 8 * i), (90, 10 + 8 * i))
        page.draw_line((10 + 8 * i, 10), (10 + 8 * i, 90))
    if slanted:  # a 3D drawing: its depth in slanted lines
        for i in range(10):
            page.draw_line((110 + 4 * i, 110), (150 + 4 * i, 150))
    doc.save(path)
    return path

def test_a_3d_view_drawn_flat_is_asked_about(tmp_path):
    from cwc_catalogue.document.views import flat, views_not_read

    _pdf(tmp_path / 'source.pdf', slanted=True)
    details = [
        dict(id='d1', title='Section A', bbox=[0, 0, 0.5, 0.5], view_type='assembly_isometric'),
        dict(id='d2', title='Exploded view', bbox=[0.5, 0.5, 1, 1], view_type='assembly_isometric'),
        dict(id='d3', title='Section B', bbox=[0, 0, 0.5, 0.5], view_type='assembly_section_2d'),
    ]
    records = {'u': dict(unit=dict(pdf_page=1), extraction=dict(details=details))}
    views = views_not_read(tmp_path, records)
    assert [(v['detail_id'], flat(v)) for v in views] == [('d1', True), ('d2', False)]  # d3 is read
    assert views[1]['slanted'] > 0.5

def test_a_view_with_nothing_drawn_is_not_judged(tmp_path):
    from cwc_catalogue.document.views import flat, slant_share

    _pdf(tmp_path / 'source.pdf', slanted=False)
    with pymupdf.open(tmp_path / 'source.pdf') as pdf:
        assert slant_share(pdf[0], [0.6, 0.6, 1, 1]) is None  # a scan or an empty corner: no lines
    assert not flat(dict(slanted=None))
