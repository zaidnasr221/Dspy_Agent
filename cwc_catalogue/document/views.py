"""3D views (assembly_isometric) the reader recorded but did not read (reading.md), each checked against the PDF's
own lines: a 3D drawing is drawn with slanted lines (its depth); a detail whose lines are almost all horizontal,
vertical or curved is flat, a 2D drawing the reader may have taken for 3D, so its parts would be lost: asked about.
"""

import pymupdf

FLAT_SLANT = 0.1  # share of a detail's drawn line length that is slanted, below which the drawing is flat

def slant_share(page, box):
    """Share of the line length drawn inside box (page fraction) that is slanted, or None when nothing is drawn
    there (a scanned page has no lines to measure)."""
    w, h = page.rect.width, page.rect.height
    x0, y0, x1, y1 = box[0] * w, box[1] * h, box[2] * w, box[3] * h
    slanted = total = 0.0
    for drawing in page.get_drawings():
        for item in drawing['items']:
            if item[0] == 'l':
                a, b = item[1], item[2]
                length = abs(a - b)
                if length < 1 or not (x0 <= (a.x + b.x) / 2 <= x1 and y0 <= (a.y + b.y) / 2 <= y1):
                    continue
                total += length
                if abs(a.x - b.x) >= 0.5 and abs(a.y - b.y) >= 0.5:
                    slanted += length
            elif item[0] in ('re', 'c'):
                r = item[1] if item[0] == 're' else pymupdf.Rect(item[1], item[4])
                if x0 <= (r.x0 + r.x1) / 2 <= x1 and y0 <= (r.y0 + r.y1) / 2 <= y1:
                    total += abs(r.x1 - r.x0) + abs(r.y1 - r.y0)
    return round(slanted / total, 3) if total else None

def views_not_read(run, records):
    """[{page, detail_id, title, bbox, slanted}] of every 3D view recorded and not read, by page."""
    views = []
    for record in records.values():
        page = record['unit']['pdf_page']
        for detail in record['extraction']['details']:
            if detail.get('view_type') == 'assembly_isometric':
                views.append(dict(page=page, detail_id=detail['id'], title=detail['title'], bbox=detail['bbox']))
    if not views or not (run / 'source.pdf').is_file():
        return views
    with pymupdf.open(run / 'source.pdf') as pdf:
        for view in views:
            view['slanted'] = slant_share(pdf[view['page'] - 1], view['bbox'])
    return sorted(views, key=lambda v: (v['page'], v['bbox'][1], v['bbox'][0]))

def flat(view):
    """The PDF draws this 3D view with almost no slanted line: it may be a 2D drawing."""
    return view.get('slanted') is not None and view['slanted'] < FLAT_SLANT
