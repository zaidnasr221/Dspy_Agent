"""Ruled tables read from the PDF's own lines and words go beside the region as tables.json (review 2026-12-16)."""

import json

import pymupdf
import pytest

from cwc_catalogue.document.tables import region_tables

def _ruled_table(page, x0, y0, header, rows, width=90, height=18):
    """A grid with a two-line header: the first header row spans the first two columns."""
    cols = len(rows[0])
    lines = 2 + len(rows)
    for c in range(cols + 1):  # vertical rules, the one between the spanned header cells stops under it
        top = y0 + height if c == 1 else y0
        page.draw_line((x0 + c * width, top), (x0 + c * width, y0 + lines * height))
    for r in range(lines + 1):
        page.draw_line((x0, y0 + r * height), (x0 + cols * width, y0 + r * height))
    page.insert_text((x0 + 4, y0 + 12), header[0], fontsize=8)  # spans the first two columns
    page.insert_text((x0 + 2 * width + 4, y0 + 12), header[1], fontsize=8)
    for c, text in enumerate(header[2:]):
        page.insert_text((x0 + c * width + 4, y0 + height + 12), text, fontsize=8)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            page.insert_text((x0 + c * width + 4, y0 + (r + 2) * height + 12), text, fontsize=8)

def _page():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    rows = [['Mullion', '322250', '50 mm'], ['Transom', '322260', '65 mm'], ['Insert', '322270', '85 mm']]
    _ruled_table(page, 60, 80, ['Profile', 'Size', 'Name', 'Art.-Nr.', 'Depth'], rows)
    page.insert_text((60, 400), 'A note under the table with no rules around it.', fontsize=8)
    return doc, page

def test_a_ruled_table_is_read_with_each_column_header_as_printed():
    doc, page = _page()
    [table] = region_tables(page, [0, 0, 1, 1])
    assert table['header'] == ['Profile Name', 'Profile Art.-Nr.', 'Size Depth']
    assert [row['cells'] for row in table['rows']] == [
        ['Mullion', '322250', '50 mm'],
        ['Transom', '322260', '65 mm'],
        ['Insert', '322270', '85 mm'],
    ]
    assert all(0 <= v <= 1 for v in table['box'])  # page fractions, like native.txt
    doc.close()

def test_a_table_outside_the_region_is_not_sent():
    doc, page = _page()
    assert region_tables(page, [0, 0.6, 1, 1]) == []
    doc.close()

def test_a_page_with_no_text_layer_gives_no_table():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for c in range(4):
        page.draw_line((60 + c * 90, 80), (60 + c * 90, 170))
    for r in range(6):
        page.draw_line((60, 80 + r * 18), (330, 80 + r * 18))
    assert region_tables(page, [0, 0, 1, 1]) == []
    doc.close()

def test_the_region_gets_its_tables_beside_its_images(tmp_path):
    from cwc_catalogue.document.source import prepare_images

    doc, page = _page()
    run = tmp_path / 'run'
    (run / 'images').mkdir(parents=True)
    (run / 'index').mkdir()
    doc.save(run / 'source.pdf')
    page.get_pixmap(dpi=36).save(run / 'images' / 'p0001.png')
    from cwc_catalogue.document.tables import page_tables

    ruled = [dict(box=t['box'], header=t['header'], rows=t['rows'], sections=t['sections']) for t in page_tables(page)]
    (run / 'index' / 'p0001.json').write_text(json.dumps(dict(native_lines=[], ruled_tables=ruled)), encoding='utf-8')
    folder = tmp_path / 'inputs'
    unit = dict(unit_id='p0001:full', pdf_page=1, bbox=[0, 0, 1, 1])
    prepare_images(run, unit, folder)
    [table] = json.loads((folder / 'tables.json').read_text(encoding='utf-8'))
    assert table['rows'][0]['cells'][1] == '322250'
    prepare_images(run, dict(unit, unit_id='p0001:r2', bbox=[0, 0.6, 1, 1]), folder)
    assert not (folder / 'tables.json').exists()  # no table in that region: no file
    doc.close()

def _upright_on_screen(rotation, rows, double=False):
    """A page stored with /Rotate rotation whose ruled table reads upright on screen (drawn in screen coordinates):
    landscape pages are often stored this way. double: every vertical rule stroked twice, a hair apart."""
    doc = pymupdf.open()
    turned = rotation in (90, 270)
    page = doc.new_page(width=842 if turned else 595, height=595 if turned else 842)
    page.set_rotation(rotation)

    def at(x, y):  # screen point -> stored point
        return pymupdf.Point(x, y) * page.derotation_matrix

    x0, y0, width, height = 60, 80, 90, 18
    for c in range(len(rows[0]) + 1):
        page.draw_line(at(x0 + c * width, y0 + 0.9), at(x0 + c * width, y0 + len(rows) * height))
        if double:
            page.draw_line(at(x0 + c * width + 0.1, y0 + 1.1), at(x0 + c * width + 0.1, y0 + len(rows) * height))
    for r in range(len(rows) + 1):
        page.draw_line(at(x0, y0 + r * height), at(x0 + len(rows[0]) * width, y0 + r * height))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            page.insert_text(at(x0 + c * width + 4, y0 + r * height + 12), text, fontsize=8, rotate=rotation)
    return doc, page

ROWS = [['Name', 'Art.-Nr.', 'Depth'], ['Mullion', '322250', '50 mm'], ['Transom', '322260', '65 mm']]

def test_a_rotated_page_is_read_as_shown():
    for rotation in (0, 90, 180, 270):
        doc, page = _upright_on_screen(rotation, ROWS)
        [table] = region_tables(page, [0, 0, 1, 1])
        assert table['header'] == ROWS[0], rotation
        assert [row['cells'] for row in table['rows']] == ROWS[1:], rotation
        w, h = page.rect.width, page.rect.height  # the page as shown, like the region's box
        assert table['box'][:2] == [round(60 / w, 3), round(80 / h, 3)], rotation
        assert region_tables(page, [0, 0.5, 1, 1]) == [], rotation  # the region below the table gets none
        doc.close()

def test_a_table_with_its_rules_stroked_twice_is_read_once():
    doc, page = _upright_on_screen(0, ROWS, double=True)
    [table] = region_tables(page, [0, 0, 1, 1])
    assert [row['cells'] for row in table['rows']] == ROWS[1:]
    doc.close()

def test_a_part_table_set_the_other_way_round_with_one_row_of_numbers_is_read():
    rows = [['Name', 'Mullion', 'Transom', 'Cap'], ['Art.-Nr.', '322250', '322260', '322270']]
    doc, page = _upright_on_screen(0, rows)
    [table] = region_tables(page, [0, 0, 1, 1])
    assert ['Art.-Nr.', '322250', '322260', '322270'] in [row['cells'] for row in table['rows']] + [table['header']]
    doc.close()
    # a header over one row of one article is no table of parts (its article column holds one number)
    doc, page = _upright_on_screen(0, [['Name', 'Art.-Nr.', 'Depth'], ['Mullion', '322250', '50 mm']])
    assert region_tables(page, [0, 0, 1, 1]) == []
    doc.close()

def test_the_tables_of_one_pdf_are_never_served_for_another(tmp_path):
    from cwc_catalogue.document.tables import page_tables

    first, _ = _upright_on_screen(0, ROWS)
    first.save(tmp_path / 'a.pdf')
    empty = pymupdf.open()
    empty.new_page(width=595, height=842).insert_text((60, 100), '322250 322260', fontsize=8)
    empty.save(tmp_path / 'b.pdf')
    with pymupdf.open(tmp_path / 'a.pdf') as pdf:
        assert len(page_tables(pdf[0])) == 1
        assert len(page_tables(pdf[0])) == 1  # the page read again: from the cache, the same
    with pymupdf.open(tmp_path / 'b.pdf') as pdf:
        assert page_tables(pdf[0]) == []
    first.save(tmp_path / 'b.pdf')  # the file changed on disk: read again
    with pymupdf.open(tmp_path / 'b.pdf') as pdf:
        assert len(page_tables(pdf[0])) == 1

def test_pages_indexed_in_processes_give_the_same_records_with_their_ruled_tables(tmp_path, monkeypatch):
    from cwc_catalogue.core.queue import WorkQueue
    from cwc_catalogue.core.storage import dump
    from cwc_catalogue.document.source import index

    doc = pymupdf.open()
    for n in range(9):
        page = doc.new_page(width=595, height=842)
        if n % 3 == 0:
            rows = [
                ['Mullion', '32225' + str(n), '50 mm'],
                ['Transom', '32226' + str(n), '65 mm'],
                ['Insert', '32227' + str(n), '85 mm'],
            ]
            _ruled_table(page, 60, 80, ['Profile', 'Size', 'Name', 'Art.-Nr.', 'Depth'], rows)
        page.insert_text((60, 600), f'Page {n + 1}', fontsize=8)
    records = {}
    for workers in ('1', '3'):
        monkeypatch.setenv('CWC_INDEX_WORKERS', workers)
        run = tmp_path / workers
        run.mkdir()
        doc.save(run / 'source.pdf')
        dump(run / 'source.json', dict(source_sha256='sha', page_count=9))
        pages = index(run, WorkQueue(run / 'work'))
        records[workers] = [{k: v for k, v in p.items() if k != 'image_sha256'} for p in pages]
    assert records['1'] == records['3']  # the same records, read here or in 3 processes
    tables = [len(p['ruled_tables']) for p in records['3']]
    assert tables == [1, 0, 0] * 3
    assert records['3'][0]['ruled_tables'][0]['rows'][0][1] == '322250'
    doc.close()

@pytest.mark.parametrize(
    'numbers',
    [
        ['12345678', '12345679', '12345680'],
        ['08127000N', '08127100N', '08127200N'],
        ['720-33-225-00', '720-33-226-00', '720-33-227-10'],
    ],
)
def test_a_table_of_long_or_dashed_article_numbers_is_sent(numbers):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _ruled_table(page, 60, 80, ['Part', 'Size', 'Name', 'Code', 'Depth'], [['Gasket', n, '5 mm'] for n in numbers])
    [table] = region_tables(page, [0, 0, 1, 1])
    assert [row['cells'][1] for row in table['rows']] == numbers
    doc.close()

def test_a_box_of_a_drawing_with_a_hole_size_is_not_sent():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for x in (60, 150, 240):
        page.draw_line((x, 80), (x, 116))
    for y in (80, 98, 116):
        page.draw_line((60, y), (240, y))
    page.insert_text((64, 92), '12345678', fontsize=8)
    page.insert_text((154, 92), 'dia 3.2', fontsize=8)
    page.insert_text((154, 110), 'dia 12', fontsize=8)
    assert region_tables(page, [0, 0, 1, 1]) == []
    doc.close()

def _pictogram_table(symbols=('Ix', 'Iy', 'Wx')):
    """A table of section values: over each value column a boxed pictogram (its symbol inside), the unit under it."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    x, top, body, row, n = 40, 60, 130, 30, 3
    edges = [x + 80 * c for c in range(2 + len(symbols))]
    for e in edges:
        page.draw_line((e, top), (e, body + row * n))
    for y in [top, *(body + row * r for r in range(n + 1))]:
        page.draw_line((edges[0], y), (edges[-1], y))
    page.insert_text((edges[0] + 8, 98), 'Art.-Nr.', fontsize=9)
    for c, symbol in enumerate(symbols, 1):
        page.draw_rect((edges[c] + 6, top + 5, edges[c + 1] - 6, top + 45), color=(0, 0, 0), width=0.5)
        page.insert_text((edges[c] + 20, top + 28), symbol, fontsize=14)
        page.insert_text((edges[c] + 26, top + 62), 'cm', fontsize=9)
        page.insert_text((edges[c] + 40, top + 58), '4' if symbol[0] == 'I' else '3', fontsize=6)  # raised, apart
    for r in range(n):
        values = [f'12345{r}', '827.1', '74.9', '68.7'][: len(edges) - 1]
        for c, value in enumerate(values):
            page.insert_text((edges[c] + 20, body + row * r + 18), value, fontsize=9)
    return doc, page

def test_a_column_is_named_from_the_top_of_its_header_its_unit_is_printed_under_the_name():
    """The boxes of the pictograms are no columns, and a line of units is header, not the first row of values."""
    doc, page = _pictogram_table()
    [table] = region_tables(page, [0, 0, 1, 1])
    assert table['header'] == ['Art.-Nr.', 'Ix cm4', 'Iy cm4', 'Wx cm3']
    assert [row['cells'] for row in table['rows']] == [[f'12345{r}', '827.1', '74.9', '68.7'] for r in range(3)]
    doc.close()
