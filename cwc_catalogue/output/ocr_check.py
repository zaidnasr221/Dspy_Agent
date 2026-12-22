"""A second, independent reading of the scanned pages: the article numbers read on them against local OCR.

A page with a text layer confirms the numbers read on it (readings.py, grounding); a scan has only the reader's own
transcription, which repeats its mistakes. Local OCR reads the page again, after the reading and without a model
call: it is never sent to the reader and never changes a value. What the two do not agree on is a question:
- a number the reader gives and OCR does not find, nor on the part's own place turned either way (a number printed
  along a profile): it may be misread;
- a number OCR finds, printed like the article numbers of this catalogue, that is nowhere in the reading: a part may
  be missing.
The result is ocr_check.json in the run folder; the export lists its questions (output/export.py).
"""

import re
import traceback
from collections import defaultdict

import pymupdf

from cwc_catalogue.core.storage import dump, read
from cwc_catalogue.document import source
from cwc_catalogue.knowledge import rules
from cwc_catalogue.postprocess.articles import article_columns

FILE = 'ocr_check.json'
FOLDER = 'ocr_check'  # the pages' OCR; apart from search_ocr_v1, which is an input of a --target-pages reading
MARGIN = 0.02  # around a part's box, which is approximate (page fraction)
CROP_PIXELS = 600  # longest side of the part's place read again

def _key(text):
    return re.sub(r'[^A-Z0-9]', '', str(text).upper())

def _shape(article):
    """How a number is printed: '12.345' is '99.999', 'AB012' is 'AA999'; spaces are left out."""
    return re.sub(r'[A-Za-z]', 'A', re.sub(r'\d', '9', re.sub(r'\s', '', article)))

def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)

def _articles(extraction):
    """{article number: its box} of the parts and the article columns of the tables."""
    found = {}
    for node in extraction['nodes']:
        if rules.literal_article(node['article_id'], node['kind']):
            found.setdefault(node['article_id'], node['bbox'])
    for table in extraction['tables']:
        columns = article_columns(table)
        for row in table['rows']:
            for header, cell in zip(table['columns'], row['cells']):
                for article in rules.table_articles(cell)[0] if header in columns else ():
                    found.setdefault(article, row['bbox'])
    return found

def _inside(line, boxes):
    x, y = (line['bbox'][0] + line['bbox'][2]) / 2, (line['bbox'][1] + line['bbox'][3]) / 2
    return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes)

def _close(a, b):
    """The same number but for one character: one of the two readings is wrong."""
    a, b = _key(a), _key(b)
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1

def on_place(page, box, article, engine):
    """OCR reads the number on the part's own place, turned either way (a number printed along a profile) or upright."""
    width, height = page.rect.width, page.rect.height
    clip = pymupdf.Rect(
        (box[0] - MARGIN) * width, (box[1] - MARGIN) * height, (box[2] + MARGIN) * width, (box[3] + MARGIN) * height
    )
    clip &= page.rect
    zoom = CROP_PIXELS / max(clip.width, clip.height, 1)
    for angle in (90, 270, 0):
        image = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom).prerotate(angle), clip=clip)
        if _key(article) in _key(''.join(row[1] for row in source.ocr_rows(engine, image.tobytes('png')))):
            return True
    return False

def compare(readings, lines, shapes, reread, complete=True):
    """The questions of one page. readings: its regions' records; lines: its OCR lines; shapes: how the catalogue's
    article numbers are printed; reread(box, article): the number is found
    on the part's place; complete: every region of the page was read."""
    page_text = _key(''.join(line['text'] for line in lines))
    known = '|'.join(_key(s) for r in readings for s in _strings([r['extraction'], r['source_text']]))
    # a 3D view is not read (reading.md): its numbers are no missing parts
    views = [
        d['bbox'] for r in readings for d in r['extraction']['details'] if d.get('view_type') == 'assembly_isometric'
    ]
    unread = {}
    for line in lines:
        for article in rules.table_articles(line['text'])[0]:
            if _shape(article) in shapes and _key(article) not in known and not _inside(line, views):
                unread.setdefault(article, line['bbox'])
    found = []
    for article, box in {a: b for r in readings for a, b in _articles(r['extraction']).items()}.items():
        if _key(article) in page_text or reread(box, article):
            continue
        near = next((other for other in unread if _close(article, other)), None)
        unread.pop(near, None)  # one question for the two readings of one number
        found.append(dict(kind='not_confirmed', article_id=article, ocr_reads=near, bbox=box))
    if complete:
        found += [dict(kind='not_read', article_id=a, ocr_reads=a, bbox=box) for a, box in unread.items()]
    return found

def check_scans(run, records, incomplete=()):
    """Write ocr_check.json for the scanned pages of the run's readings. records: {unit id: committed reading};
    incomplete: pages with a region not read. It never fails a run whose pages are read and paid for: without the
    OCR extra, or when OCR fails, the file says so and nothing is asked."""
    by_page = defaultdict(list)
    for record in records.values():
        by_page[record['unit']['pdf_page']].append(record)
    index = {n: read(run / 'index' / f'p{n:04}.json') for n in sorted(by_page)}
    scans = [n for n in index if source.scanned_page(run, n, index[n].get('native_text'))]
    if not scans:
        (run / FILE).unlink(missing_ok=True)
        return None
    result = dict(status='checked', pages=scans, unread_by_ocr=[], findings=[])
    try:
        engine = source.ocr_engine()
        source.ocr_pages(run, [index[n] for n in scans], FOLDER)
        shapes = {_shape(a) for record in records.values() for a in _articles(record['extraction'])}
        with pymupdf.open(run / 'source.pdf') as pdf:
            for n in scans:
                lines = read(run / FOLDER / f'p{n:04}.json').get('lines') or []
                if not any(rules.table_articles(line['text'])[0] for line in lines):
                    if any(_articles(record['extraction']) for record in by_page[n]):
                        result['unread_by_ocr'].append(n)  # no second reading of its numbers: nothing to compare
                    continue
                reread = lambda box, article, page=pdf[n - 1]: on_place(page, box, article, engine)
                found = compare(by_page[n], lines, shapes, reread, n not in incomplete)
                result['findings'] += [dict(pdf_page=n, **item) for item in found]
    except Exception as error:  # OCR is a second look: the readings are published without it
        traceback.print_exc()
        result = dict(
            status=f'not checked: {type(error).__name__}: {error}'[:300], pages=scans, unread_by_ocr=[], findings=[]
        )
    print(
        f"[ocr_check] {len(scans)} scanned pages, {result['status']}, {len(result['findings'])} questions", flush=True
    )
    dump(run / FILE, result)
    return result

MESSAGES = {
    'not_confirmed': '{article_id}: read on a scanned page, but a second reading (OCR) does not find it{near}',
    'not_read': '{article_id}: a second reading (OCR) finds it on a scanned page, but it is nowhere in the reading',
}

def findings(run):
    """[(message, provenance)] of the saved check, for the reviewer's questions."""
    saved = read(run / FILE) if (run / FILE).is_file() else dict(findings=[])
    return [
        (
            MESSAGES[f['kind']].format(
                article_id=f['article_id'], near=f"; it reads {f['ocr_reads']}" if f['ocr_reads'] else ''
            ),
            dict(pdf_page=f['pdf_page'], bbox=f['bbox']),
        )
        for f in saved['findings']
    ]
