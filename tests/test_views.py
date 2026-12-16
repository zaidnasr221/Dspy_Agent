"""3D views recorded and not read, checked against the PDF's lines (document/views.py)."""

import math

import pymupdf

def _flat(page, x=10, y=10):  # a flat drawing: horizontal and vertical lines
    for i in range(10):
        page.draw_line((x, y + 8 * i), (x + 80, y + 8 * i))
        page.draw_line((x + 8 * i, y), (x + 8 * i, y + 80))

def _depth(page, x=110, y=110):  # a 3D drawing: its depth in a few slanted lines (30 and 45 degrees)
    for angle, (dx, dy) in ((30, (0, 0)), (30, (10, 25)), (45, (30, 5)), (45, (5, 35))):
        run = 40 * math.cos(math.radians(angle)), 40 * math.sin(math.radians(angle))
        page.draw_line((x + dx, y + dy), (x + dx + run[0], y + dy - run[1]))

def _hatched(page, x=10, y=110):  # a 2D cut section with 45 degree hatching: evenly spaced parallel lines
    _flat(page, x, y)
    for i in range(16):
        page.draw_line((x + 5 * i, y), (x + 5 * i + 20, y + 20))

def _pdf(path, rotation=0):
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    _flat(page)
    _depth(page)
    _hatched(page)
    page.set_rotation(rotation)
    doc.save(path)
    return path

def _records(*details):
    return {'u': dict(unit=dict(pdf_page=1), extraction=dict(details=list(details)))}

def test_a_3d_view_drawn_flat_or_hatched_is_asked_about(tmp_path):
    from cwc_catalogue.document.views import flat, views_not_read

    _pdf(tmp_path / 'source.pdf')
    views = views_not_read(
        tmp_path,
        _records(
            dict(id='d1', title='Section A', bbox=[0, 0, 0.5, 0.5], view_type='assembly_isometric'),
            dict(id='d2', title='Exploded view', bbox=[0.5, 0.5, 1, 1], view_type='assembly_isometric'),
            dict(id='d3', title='Cut B', bbox=[0, 0.5, 0.5, 1], view_type='assembly_isometric'),
            dict(id='d4', title='Section C', bbox=[0, 0, 0.5, 0.5], view_type='assembly_section_2d'),
        ),
    )
    # flat: asked about; drawn in depth: not; hatching is no depth: asked about; d4 is read
    assert [(v['detail_id'], flat(v)) for v in views] == [('d1', True), ('d3', True), ('d2', False)]
    assert views[2]['slanted'] > 0.5

def test_a_rotated_page_is_measured_as_shown(tmp_path):
    from cwc_catalogue.document.views import slant_share

    doc = pymupdf.open()
    page = doc.new_page(width=200, height=300)
    # a landscape page: drawn turned, so its depth lines (60 degrees here) show at 30 degrees once the page turns
    run = 40 * math.cos(math.radians(60)), 40 * math.sin(math.radians(60))
    for i in range(5):
        page.draw_line((110 + 7 * i, 200 + 3 * i * i), (110 + 7 * i + run[0], 200 + 3 * i * i - run[1]))
    page.set_rotation(90)
    doc.save(tmp_path / 'source.pdf')
    with pymupdf.open(tmp_path / 'source.pdf') as pdf:
        page = pdf[0]
        shown = pymupdf.Rect(100, 150, 190, 250) * page.rotation_matrix
        box = [shown.x0 / page.rect.width, shown.y0 / page.rect.height]
        box += [shown.x1 / page.rect.width, shown.y1 / page.rect.height]
        assert slant_share(page, box) > 0.5
        unturned = [100 / page.rect.width, 150 / page.rect.height, 190 / page.rect.width, 250 / page.rect.height]
        assert not slant_share(page, unturned)  # where the lines lie before turning shows nothing of them

def test_one_view_read_in_two_regions_is_listed_once(tmp_path):
    from cwc_catalogue.document.views import views_not_read

    detail = dict(id='d1', title='Exploded view', bbox=[0.5, 0.5, 1, 1], view_type='assembly_isometric')
    records = _records(detail)
    records['v'] = dict(unit=dict(pdf_page=1), extraction=dict(details=[dict(detail, id='d9', bbox=[0.5, 0.4, 1, 1])]))
    assert len(views_not_read(tmp_path, records)) == 1  # no source.pdf: listed, not measured

def test_a_view_with_nothing_drawn_is_not_judged(tmp_path):
    from cwc_catalogue.document.views import flat, slant_share

    doc = pymupdf.open()
    doc.new_page(width=200, height=200)
    doc.save(tmp_path / 'source.pdf')
    with pymupdf.open(tmp_path / 'source.pdf') as pdf:
        assert slant_share(pdf[0], [0.6, 0.6, 1, 1]) is None  # a scan or an empty corner: no lines
    assert not flat(dict(slanted=None))
