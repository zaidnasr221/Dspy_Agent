"""3D views (assembly_isometric) the reader recorded but did not read (reading.md), each checked against the PDF's
own lines: a 3D drawing shows its depth with slanted lines (30 degrees isometric, 45 oblique); a detail with almost
none is flat, a 2D drawing the reader may have taken for 3D, so its parts would be lost: asked about. Hatching of a
cut section is no depth and is not counted: ten or more parallel lines at an even spacing.
"""

import math
import statistics
from collections import defaultdict

import pymupdf

FLAT_SLANT = 0.1  # share of a detail's drawn line length that is slanted, below which the drawing is flat
SLANTED = (10, 80)  # degrees from the horizontal (either way) of a slanted line
HATCH_LINES = 10  # parallel lines at an even spacing, at least this many: hatching

def _lines(page):
    """The page's straight lines and the outlines of its rectangles and curves, as shown on the page (a rotated
    page's drawings are turned like its view): [(start, end)] and [(rect)]."""
    turn = page.rotation_matrix
    lines, boxes = [], []
    for drawing in page.get_drawings():
        for item in drawing['items']:
            if item[0] == 'l':
                lines.append((item[1] * turn, item[2] * turn))
            elif item[0] in ('re', 'c'):
                rect = item[1] if item[0] == 're' else pymupdf.Rect(item[1], item[4])
                boxes.append(rect * turn)
    return lines, boxes

def _hatching(lines, angle):
    """Lines of one angle that are hatching: HATCH_LINES or more, evenly spaced across their direction."""
    if len(lines) < HATCH_LINES:
        return False
    turn = math.radians(angle)
    across = sorted((a.x + b.x) / 2 * -math.sin(turn) + (a.y + b.y) / 2 * math.cos(turn) for a, b in lines)
    gaps = [q - p for p, q in zip(across, across[1:]) if q - p > 0.3]  # two pieces of one line: no gap
    return len(gaps) >= HATCH_LINES - 2 and statistics.pstdev(gaps) < 0.35 * statistics.mean(gaps)

def slant_share(page, box, drawn=None):
    """Share of the line length drawn inside box (page fraction) that is slanted, hatching left out, or None when
    nothing is drawn there (a scanned page has no lines to measure). drawn: _lines(page), read once per page."""
    lines, boxes = drawn or _lines(page)
    w, h = page.rect.width, page.rect.height
    x0, y0, x1, y1 = box[0] * w, box[1] * h, box[2] * w, box[3] * h
    total, by_angle = 0.0, defaultdict(list)
    for a, b in lines:
        length = abs(a - b)
        if length < 1 or not (x0 <= (a.x + b.x) / 2 <= x1 and y0 <= (a.y + b.y) / 2 <= y1):
            continue
        total += length
        angle = math.degrees(math.atan2(b.y - a.y, b.x - a.x)) % 180
        if SLANTED[0] <= min(angle, 180 - angle) <= SLANTED[1]:
            by_angle[round(angle)].append((a, b))
    slanted = sum(abs(a - b) for angle, group in by_angle.items() if not _hatching(group, angle) for a, b in group)
    for r in boxes:
        if x0 <= (r.x0 + r.x1) / 2 <= x1 and y0 <= (r.y0 + r.y1) / 2 <= y1:
            total += abs(r.x1 - r.x0) + abs(r.y1 - r.y0)
    return round(slanted / total, 3) if total else None

def views_not_read(run, records):
    """[{page, detail_id, title, bbox, slanted}] of every 3D view recorded and not read, by page; one detail read in
    two regions (the same title on the same page) once."""
    views, seen = [], set()
    for record in records.values():
        page = record['unit']['pdf_page']
        for detail in record['extraction']['details']:
            key = (page, ' '.join(str(detail.get('title') or '').casefold().split()))
            if detail.get('view_type') == 'assembly_isometric' and key not in seen:
                seen.add(key)
                views.append(dict(page=page, detail_id=detail['id'], title=detail['title'], bbox=detail['bbox']))
    if not views or not (run / 'source.pdf').is_file():
        return sorted(views, key=lambda v: (v['page'], v['bbox'][1], v['bbox'][0]))
    with pymupdf.open(run / 'source.pdf') as pdf:
        drawn = {}
        for view in views:
            page = pdf[view['page'] - 1]
            if view['page'] not in drawn:
                drawn[view['page']] = _lines(page)
            view['slanted'] = slant_share(page, view['bbox'], drawn[view['page']])
    return sorted(views, key=lambda v: (v['page'], v['bbox'][1], v['bbox'][0]))

def flat(view):
    """The PDF draws this 3D view with almost no slanted line besides hatching: it may be a 2D drawing."""
    return view.get('slanted') is not None and view['slanted'] < FLAT_SLANT
