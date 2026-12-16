"""Ruled tables read from the PDF's own lines and words go beside the region as tables.json (review 2026-12-16)."""

import json

import pymupdf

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
    (run / 'index' / 'p0001.json').write_text(json.dumps(dict(native_lines=[])), encoding='utf-8')
    folder = tmp_path / 'inputs'
    unit = dict(unit_id='p0001:full', pdf_page=1, bbox=[0, 0, 1, 1])
    prepare_images(run, unit, folder)
    [table] = json.loads((folder / 'tables.json').read_text(encoding='utf-8'))
    assert table['rows'][0]['cells'][1] == '322250'
    prepare_images(run, dict(unit, unit_id='p0001:r2', bbox=[0, 0.6, 1, 1]), folder)
    assert not (folder / 'tables.json').exists()  # no table in that region: no file
    doc.close()
