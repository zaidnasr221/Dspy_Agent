"""Ruled tables read from the PDF's own lines and words, with no model (review 2026-12-16).

A table is a set of long vertical rules standing side by side over the same height. Its columns are those
rules; its rows are the lines of words between them. A cell with no rule closing it spans: a value with no
horizontal rule under it in its column fills each row it covers, and with no vertical rule beside it, each
column it covers. Header rows (above the first row of numbers) are joined per column, as printed. The reader
gets these tables beside the page (tables.json) so it copies the header of each column and each cell as printed
instead of guessing them from the image; a page with no text layer (a scan, text drawn as outlines) gives none.
"""

import os
import re
import threading
from collections import OrderedDict, defaultdict

import pymupdf

# What this module sends the reader (tables.json): part of every reading contract (core/reading_contract.py), so a
# change here that changes a table sent must bump it, and saved readings made with the old tables are not reused.
# 3: a table with one row of numbers set the other way round is sent again
# 4: a table of 8 to 10 digit or of dashed article numbers is sent
# 5: the units printed under the column names are header, not the first row; the boxes of its pictograms are no columns
TABLES_VERSION = 5

# an article number as catalogues print them: 5 to 10 digits, letters and digits, four groups or more joined by dashes
# (three may be a date), or 3 + 3 spaced opening a cell. Narrower than rules.table_articles on purpose: with that rule
# the small boxes beside a drawing were taken for tables.
ARTICLE = re.compile(r'(?<![\d.,])(\d{5,10}|[A-Z]{1,4}-?\d{3,6}|\d{3}(?:-\d{2,}){3,})(?![\d.,])|^\d{3} \d{3}(?![\d.,])')

def _framed(h, box, top=None, share=0.8):
    """A horizontal rule (or rules side by side) runs across the table above its first row of data (within
    top - 15 .. top) or along its bottom."""
    x0, y0, x1, y1 = box

    def cover(y):
        spans = sorted((max(a, x0), min(b, x1)) for yy, a, b in h if abs(yy - y) <= 2.5 and b > x0 and a < x1)
        total, end = 0.0, x0
        for a, b in spans:
            if b > end:
                total += b - max(a, end)
                end = b
        return total / max(x1 - x0, 1e-6)

    if cover(y1) >= share:
        return True
    above = {
        round(y, 1)
        for y, a, b in h
        if (top if top is not None else y0) - 15 <= y <= (top if top is not None else y0) + 1
    }
    return any(cover(y) >= share for y in above)

def is_table(t):
    """A grid of words is a table of parts when one of its columns holds an article number in most rows
    (dimension strips and boxes of a drawing do not)."""
    rows = t['rows']
    if not rows or not t.get('framed', True):
        return False
    filled = sum(bool(x) for row in rows for x in row) / max(1, len(rows) * len(rows[0]))
    if filled < 0.4:  # drawings set side by side: their labels fill few of the cells
        return False
    column = any(
        sum(bool(ARTICLE.search(row[c])) for row in rows) >= max(2, 0.6 * len(rows)) for c in range(len(t['header']))
    )
    # or a table set the other way round: its article numbers along a row
    return column or any(len({x for x in row if ARTICLE.search(x)}) >= 3 for row in rows)

# The rules and the tables of the last pages read, by page (a page split into regions is read once). The key names
# the file and its state on disk, so another PDF or a changed one is never served; a document with no file (one built
# in memory) is not kept.
_CACHE = OrderedDict()
_LOCK = threading.Lock()

def _page_key(page, what):
    path = page.parent.name
    if not path or not os.path.isfile(path):
        return None
    stat = os.stat(path)
    return (what, os.path.abspath(path), stat.st_size, stat.st_mtime_ns, page.number, page.rotation, tuple(page.rect))

def _cached(page, what, compute):
    key = _page_key(page, what)
    if key is None:
        return compute()
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    value = compute()
    with _LOCK:
        _CACHE[key] = value
        while len(_CACHE) > 32:
            _CACHE.popitem(last=False)
    return value

def page_words(page):
    """The PDF's own words as (x0, y0, x1, y1, text) in the page as shown: a rotated page's words come
    unrotated and are turned like its image."""
    words = page.get_text('words')
    if not page.rotation:  # nothing to turn (and turning every word costs time)
        return [tuple(w[:5]) for w in words]
    m = page.rotation_matrix
    return [(*(pymupdf.Rect(w[:4]) * m), w[4]) for w in words]

def rules(page, min_len=6):
    """(vertical, horizontal) rules of the page as shown (turned like its image on a rotated page)."""
    return _cached(page, ('rules', min_len), lambda: _rules(page, min_len))

def _rules(page, min_len):
    m = page.rotation_matrix if page.rotation else None  # a page not rotated needs no turning
    v, h = [], []
    for d in page.get_cdrawings():  # plain numbers: twice as fast as get_drawings, on pages of many thousand lines
        # a letter drawn as an outline is a filled shape (no stroke): the sides of its polygon are not rules
        outline = d.get('type') == 'f'
        for it in d['items']:
            if it[0] == 'l' and not outline:
                (ax, ay), (bx, by) = [pymupdf.Point(p) * m for p in it[1:3]] if m else it[1:3]
                if abs(ax - bx) < 0.5 and abs(ay - by) >= min_len:
                    v.append((ax, min(ay, by), max(ay, by)))
                elif abs(ay - by) < 0.5 and abs(ax - bx) >= min_len:
                    h.append((ay, min(ax, bx), max(ax, bx)))
            elif it[0] == 're':
                left, top, right, bottom = pymupdf.Rect(it[1]) * m if m else it[1]
                x0, x1, y0, y1 = min(left, right), max(left, right), min(top, bottom), max(top, bottom)
                if x1 - x0 < 1.5 and y1 - y0 >= min_len:
                    v.append(((x0 + x1) / 2, y0, y1))
                elif y1 - y0 < 1.5 and x1 - x0 >= min_len:
                    h.append(((y0 + y1) / 2, x0, x1))
                elif d.get('color') is not None:  # a stroked cell box: its four sides are rules
                    if y1 - y0 >= min_len:
                        v += [(x0, y0, y1), (x1, y0, y1)]
                    if x1 - x0 >= min_len:
                        h += [(y0, x0, x1), (y1, x0, x1)]
    return v, h

def cluster(values, tol):
    out = []
    for x in sorted(values):
        if out and x - out[-1][-1] <= tol:
            out[-1].append(x)
        else:
            out.append([x])
    return [sum(c) / len(c) for c in out]

def covered(segments, at, y, tol=1.0):
    """A rule at position `at` crossing `y` (vertical rule at x, or horizontal at y with x range)."""
    return any(abs(p - at) <= tol and a - 0.5 <= y <= b + 0.5 for p, a, b in segments)

def candidate_boxes(page, words, min_cols=2, min_rows=2, tol=2.0):
    """Boxes of tables. A band is a set of vertical rules that start and end at the same heights (a row of
    cells, or a block of rows); bands stacked one under the other with most of their rules at the same x
    are one table. A table needs min_cols columns and min_rows lines of words."""
    v, _ = rules(page)
    spans = defaultdict(list)
    for x, a, b in v:
        if b - a >= 6:
            spans[round(a / tol), round(b / tol)].append(x)
    _, h = rules(page)

    def joined(x, edge, sides):  # a horizontal rule at the band's top or bottom runs from its edge to x
        lo, hi = min(x, edge), max(x, edge)
        return any(a <= lo + 1.5 and b >= hi - 1.5 for a, b in sides)

    bands = []
    for (a, b), xs in spans.items():
        xs = cluster(xs, 1.0)
        if len(xs) >= min_cols + 1:
            y0, y1 = a * tol, b * tol
            # the horizontal rules at the band's top or bottom, found once for all its outer sides
            sides = [(lo, hi) for y, lo, hi in h if abs(y - y0) <= 2.5 or abs(y - y1) <= 2.5]
            # the band's outer side drawn as one longer rule (it also runs down a title row) is an edge too
            for x, top, bottom in v:
                if top <= y0 + 2 and bottom >= y1 - 2 and bottom - top <= 1.5 * (y1 - y0) + 30:
                    if (xs[0] - 80 <= x < xs[0] - 1 and joined(x, xs[0], sides)) or (
                        xs[-1] + 1 < x <= xs[-1] + 80 and joined(x, xs[-1], sides)
                    ):
                        xs = cluster(xs + [x], 1.0)
            bands.append(dict(y0=y0, y1=y1, xs=xs))
    tables = []
    for band in sorted(bands, key=lambda b: b['y0']):
        for t in tables:
            shared = sum(any(abs(x - y) <= 1.5 for y in t['xs']) for x in band['xs'])
            # a gap of a section title row (a series name printed across) only between bands with the same columns
            same = shared >= 0.9 * max(len(band['xs']), len(t['xs']))
            near = band['y0'] <= t['y1'] + (25 if same else 8)
            if shared >= 0.6 * min(len(band['xs']), len(t['xs'])) and band['y0'] >= t['y1'] - 2 and near:
                t['xs'] = cluster(t['xs'] + band['xs'], 1.5)
                t['y0'], t['y1'] = min(t['y0'], band['y0']), max(t['y1'], band['y1'])
                break
        else:
            tables.append(dict(band))

    # the bands right above a table, within its width, are its header (merged header cells have fewer rules);
    # a band of another table is never taken
    def numbered(t):  # a table holding article numbers (a header band holds none)
        if words is None:
            return False
        found = [
            w
            for w in words
            if t['xs'][0] <= (w[0] + w[2]) / 2 <= t['xs'][-1]
            and t['y0'] <= (w[1] + w[3]) / 2 <= t['y1']
            and ARTICLE.fullmatch(w[4])
        ]
        return len(found) >= 2

    taken = [(t['y0'], t['y1'], t['xs'][0], t['xs'][-1]) for t in tables if numbered(t)]
    for t in tables:
        grown = True
        while grown:
            grown = False
            for band in bands:
                inside = any(
                    a - 1 <= band['y0'] and band['y1'] <= b + 1 and band['xs'][0] < x1 and band['xs'][-1] > x0
                    for a, b, x0, x1 in taken
                )
                if (
                    not inside
                    and t['y0'] - 25 <= band['y1'] <= t['y0'] + 2
                    and band['y0'] < t['y0']
                    and min(band['xs'][-1], t['xs'][-1]) - max(band['xs'][0], t['xs'][0])
                    >= 0.8 * (t['xs'][-1] - t['xs'][0])
                ):
                    t['y0'], grown = band['y0'], True

    # a box lying inside another table's box is part of it
    def within(a, b):
        return (
            a['xs'][0] >= b['xs'][0] - 2
            and a['xs'][-1] <= b['xs'][-1] + 2
            and a['y0'] >= b['y0'] - 2
            and a['y1'] <= b['y1'] + 2
        )

    # the same table found twice (its rules stroked twice, a hair apart) lies inside itself: the first is kept
    tables = [
        t
        for i, t in enumerate(tables)
        if not any(j != i and within(t, u) and (j < i or not within(u, t)) for j, u in enumerate(tables))
    ]
    boxes = []
    for t in tables:
        inside = [
            w
            for w in words or []
            if t['xs'][0] <= (w[0] + w[2]) / 2 <= t['xs'][-1] and t['y0'] <= (w[1] + w[3]) / 2 <= t['y1']
        ]
        if words is None or len(cluster([(w[1] + w[3]) / 2 for w in inside], 2.5)) >= min_rows:
            boxes.append((t['xs'][0], t['y0'], t['xs'][-1], t['y1']))
    return boxes

RAISED = re.compile(r'[(\[]?(?:mm|cm|dm|m)')

def _joined_marks(page, words):
    """The words of a table with a unit and its raised number as one ('cm' and a small '4' beside it is 'cm4', never a
    value of its own), and a symbol in the order it is read ('Iy', also when the file sets its small letter first)."""
    units = [w for w in words if RAISED.fullmatch(w[4])]
    found, taken = [], {}
    for w in words:
        if w[4] in ('2', '3', '4'):
            for u in units:
                small = w[3] - w[1] < 0.85 * (u[3] - u[1])
                if small and -1 <= w[0] - u[2] <= 4 and u[1] - 6 <= w[1] and w[1] + w[3] < u[1] + u[3]:
                    taken[u] = w
    for w in words:
        if w in taken.values():
            continue
        if w in taken:
            w = (w[0], w[1], taken[w][2], w[3], w[4] + taken[w][4])
        elif re.fullmatch(r'[a-z][A-Z]', w[4]) and not page.rotation:
            blocks = page.get_text('dict', clip=pymupdf.Rect(w[:4]))['blocks']
            spans = [s for b in blocks for line in b.get('lines', ()) for s in line['spans'] if s['text'].strip()]
            ordered = ''.join(s['text'].strip() for s in sorted(spans, key=lambda s: s['bbox'][0]))
            w = (*w[:4], ordered if sorted(ordered) == sorted(w[4]) else w[4])
        found.append(w)
    return found

def table(page, box, words, cols=None):
    x0, y0, x1, y1 = box
    v, h = rules(page)
    v = [s for s in v if x0 - 2 <= s[0] <= x1 + 2 and s[2] >= y0 - 2 and s[1] <= y1 + 2]
    h = [s for s in h if y0 - 2 <= s[0] <= y1 + 2 and s[2] >= x0 - 2 and s[1] <= x1 + 2]
    edges = cols
    cols = cols or cluster([x for x, a, b in v if x0 - 1 <= x <= x1 + 1 and b > y0 and a < y1], 1.0)
    inside = [w for w in words if x0 <= (w[0] + w[2]) / 2 <= x1 and y0 <= (w[1] + w[3]) / 2 <= y1]
    inside = _joined_marks(page, inside)
    lines = cluster([(w[1] + w[3]) / 2 for w in inside], 2.5)
    printed = list(lines)  # the lines of words, before lines closed by rules are made one row

    # rules running across the whole table close its rows: the lines of words between two of them are one row
    # (a cell printed on two lines)
    def coverage(y):  # share of the table's width a rule at y covers, its pieces (one per cell) joined
        spans = sorted((max(a, x0), min(b, x1)) for yy, a, b in h if abs(yy - y) <= 1.5 and b > x0 and a < x1)
        total, end = 0.0, x0
        for a, b in spans:
            if b > end:
                total, end = total + b - max(a, end), b
        return total / max(x1 - x0, 1e-6)

    # rules across half the table or more close its rows (a cell spanning rows breaks a rule, so not all of it);
    # the lines of words between two of them are one row (a cell printed on several lines)
    across = [y for y in cluster([s[0] for s in h], 1.5) if coverage(y) >= 0.5]
    bands = [(a, b) for a, b in zip(across, across[1:]) if any(a < y < b for y in lines)]
    banded = len(bands) >= 2
    if banded:
        loose = [y for y in lines if not any(a < y < b for a, b in bands)]
        lines = sorted([(a + b) / 2 for a, b in bands] + loose)

        def row_of(y):
            band = next(((a + b) / 2 for a, b in bands if a < y < b), None)
            return lines.index(band) if band is not None else min(range(len(lines)), key=lambda i: abs(lines[i] - y))
    else:

        def row_of(y):
            return min(range(len(lines)), key=lambda i: abs(lines[i] - y))

    n = len(cols) - 1
    near = {}  # the vertical rules at a column edge, found once for all the rows it is asked about

    def crosses(x, y):  # a vertical rule at x crosses y (covered, over the rules at x only)
        if x not in near:
            near[x] = [s for s in v if abs(s[0] - x) <= 1.0]
        return covered(near[x], x, y)

    def col_of(x):
        return next((i for i in range(n) if cols[i] <= x < cols[i + 1]), None)

    grid = defaultdict(list)
    for w in sorted(inside, key=lambda w: (round((w[1] + w[3]) / 5), w[0])):  # line by line, left to right
        c = col_of((w[0] + w[2]) / 2)
        if c is not None:
            grid[row_of((w[1] + w[3]) / 2), c].append(w[4])
    cells = [[' '.join(grid.get((r, c), [])) for c in range(n)] for r in range(len(lines))]
    own = [[bool(x) for x in row] for row in cells]  # printed in this row itself
    # spanning across columns: no vertical rule between two cells in that row
    for r, y in enumerate(lines):
        # a row on several lines (closed by rules) has a rule between two cells when any of its lines has one:
        # a header cell spanning its top line only ('Conventional glazing system') does not join the row below
        ys = [p for p in printed if abs(p - y) < 0.5] or [p for p in printed if row_of(p) == r]
        c = 0
        while c < n:
            end = c
            while end + 1 < n and not any(crosses(cols[end + 1], yy) for yy in ys):
                end += 1
            if end > c:
                text = ' '.join(x for x in cells[r][c : end + 1] if x)
                # a sentence running over three or more columns with no rule between them is a note
                # printed beside or under the grid, not a cell of it
                # (a label printed in several languages, 'Art.-Nr. Art.-N°.', is not: few distinct words)
                prose = (
                    end - c >= 2
                    and len(text) > 25
                    and sum(ch.isalpha() for ch in text) > len(text) / 2
                    and len(set(text.split())) >= 5
                )
                for k in range(c, end + 1):
                    cells[r][k] = '' if prose else text
                    own[r][k] = own[r][k] and not prose
            c = end + 1
    # a row of the table prints in many of its cells; a line printing in a few only is a label set in a cell
    # that spans several rows (a group number, a value shared by the group), not a row of its own
    most = max((sum(row) for row in own), default=0)
    real = [sum(own[r]) >= max(2, 0.4 * most) for r in range(len(lines))]
    # spanning down: no horizontal rule between rows in that column; the one value printed in that block
    # (on a row or on a label line) is each row's value
    for c in range(n):
        mid = (cols[c] + cols[c + 1]) / 2
        cuts = sorted(y for y, a, b in h if a - 1 <= mid <= b + 1 and y0 - 1 <= y <= y1 + 1)
        blocks = defaultdict(list)
        for r, y in enumerate(lines):
            blocks[sum(1 for cut in cuts if cut < y)].append(r)
        for rows in blocks.values():
            filled = {cells[r][c] for r in rows if cells[r][c]}
            if len(filled) == 1:
                for r in rows:
                    cells[r][c] = next(iter(filled))

    # header: the rows above the first row where most of its own cells are numbers
    def numeric(r):
        vals = [cells[r][c] for c in range(n) if own[r][c]]
        # a row of values: most of its cells are numbers, sizes ('4 mm') or article numbers
        return (
            real[r]
            and bool(vals)
            and sum(bool(re.match(r'^[-–(]?\d', x)) or bool(ARTICLE.search(x)) for x in vals) >= len(vals) / 2
        )

    first = next((r for r in range(len(lines)) if numeric(r)), len(lines))
    swallowed = any(ARTICLE.search(x) for r in range(first) for x in cells[r] if x)
    if banded and swallowed and first > 1 and not numeric(0):
        # rows closed by rules: the header is what stands above the first rule across the table under its top
        # (data rows need not print a number)
        first = max(1, sum(1 for y in lines if y < across[1]))
    # a header cell over several columns ('Thermal break') has its own heads under it ('Mullion', 'Transom'):
    # the row under it is header too
    while (
        0 < first < len(lines)
        and any(
            cells[first - 1][c]
            and cells[first - 1][c] == cells[first - 1][c + 1]
            and cells[first][c] != cells[first][c + 1]
            and cells[first][c]
            and cells[first][c + 1]
            for c in range(n - 1)
        )
        and not numeric(first)
        and not any(ARTICLE.search(x) for x in cells[first] if x)
    ):
        first += 1

    def title(r):  # one text printed across the table (a series name): a section title
        texts = [x for x in cells[r] if x]
        return bool(texts) and len(set(texts)) == 1 and len(texts) >= n / 2

    heads = [r for r in range(first) if not title(r)]
    header = [' '.join(dict.fromkeys(cells[r][c] for r in heads if cells[r][c])) for c in range(n)]
    opening = next((cells[r][0] or next(x for x in cells[r] if x) for r in reversed(range(first)) if title(r)), None)
    # the rows of data. A line printing one text across the table (a series name) is a section title: it is not
    # data, and the rows under it, up to the next title, belong to it
    body, sections, section = [], [], opening
    for r in range(first, len(lines)):
        texts = [x for x in cells[r] if x]
        if title(r):
            section = texts[0]
        elif cells[r] == [cells[h][c] for h in heads[:1] for c in range(n)] if heads else False:
            continue  # the header printed again (a second table of the same columns under the first)
        elif real[r] and len(set(texts)) > 1:
            body.append(r)
            sections.append(section)
    data = [cells[r] for r in body]
    if edges is None:
        # column edges are the rules that cross the data rows: boxes drawn in the header only (icons,
        # pictograms) are not columns; the table is read again with those edges
        # a rule crossing a row or two is a stroke of a drawing in a cell (a profile's outline), not a column
        # a sub-column ('links' / 'rechts') is drawn through the header, from its first line to its last (a
        # stroke of a letter drawn as an outline is as tall as one line only)
        top = [p for p in printed if row_of(p) in heads]
        tall = [s for s in v if s[2] - s[1] >= 12]

        def through_header(x):
            return bool(top) and covered(tall, x, min(top)) and covered(tall, x, max(top))

        kept = [
            x for x in cols if sum(crosses(x, lines[r]) for r in body) >= max(1, 0.5 * len(body)) or through_header(x)
        ]
        # a column edge runs on from row to row: lines of a drawing in a cell (dimension lines of a section
        # drawn in each row) stop inside their row and never cross the gap between two rows
        gaps = [(lines[a] + lines[b]) / 2 for a, b in zip(body, body[1:])]
        if gaps:
            kept = [
                x
                for i, x in enumerate(kept)
                if i in (0, len(kept) - 1)
                or through_header(x)
                or sum(crosses(x, y) or (crosses(x, y - 4) and crosses(x, y + 4)) for y in gaps) >= 0.5 * len(gaps)
            ]
        if body and len(kept) >= 3 and len(kept) < len(cols):
            return table(page, box, words, kept)
    # columns empty in every row (a pictogram's box, a gap) are left out
    keep = [c for c in range(n) if any(row[c] for row in data)]
    header, data = [header[c] for c in keep], [[row[c] for c in keep] for row in data]
    spans = [(cols[c], cols[c + 1]) for c in keep]
    return dict(
        box=[round(x, 1) for x in box],
        header=header,
        rows=data,
        sections=sections,
        columns=spans,
        framed=_framed(h, box, lines[body[0]] if body else None),
    )

def page_tables(page, words=None):
    """The tables of a page. A table printed under another with the same columns and no header of its own
    (a continuation) takes that table's header. words: (x0, y0, x1, y1, text) in page points; the PDF's own
    words when not given."""
    if words is None:
        return _cached(page, 'tables', lambda: _page_tables(page, page_words(page)))
    return _page_tables(page, words)

def _page_tables(page, words):
    found = []
    for box in candidate_boxes(page, words):
        t = table(page, box, words)
        if not is_table(t):
            continue
        if not any(t['header']):
            above = [u for u in found if u['box'][3] <= t['box'][1] and any(u['header'])]
            if above:
                u = above[-1]

                def overlap(a, b):
                    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) / max(a[1] - a[0], 1e-6)

                t['header'] = [
                    max(zip(u['columns'], u['header']), key=lambda ch: overlap(col, ch[0]))[1]
                    if max(overlap(col, c) for c in u['columns']) >= 0.5
                    else ''
                    for col in t['columns']
                ]
        found.append(t)
    return found

def region_tables(page, box, tables=None):
    """The tables of the page standing in box (a region as page fractions [x0, y0, x1, y1]), for the reader: each
    with its box as page fractions, its header per column, its rows of cells and the section title of each row,
    all as printed. A table counts when half of it or more lies in the region. Boxes are on the page as shown (a
    rotated page turned like its image), like the region's box. tables: the page's tables already read (the index
    keeps them, page_tables' box, header, rows and sections); read from the page when not given."""
    w, h = page.rect.width, page.rect.height
    x0, y0, x1, y1 = box[0] * w, box[1] * h, box[2] * w, box[3] * h
    found = []
    for t in page_tables(page) if tables is None else tables:
        a0, b0, a1, b1 = t['box']
        inside = max(0.0, min(a1, x1) - max(a0, x0)) * max(0.0, min(b1, y1) - max(b0, y0))
        if inside < 0.5 * max((a1 - a0) * (b1 - b0), 1e-6):
            continue
        found.append(
            dict(
                box=[round(a0 / w, 3), round(b0 / h, 3), round(a1 / w, 3), round(b1 / h, 3)],
                header=t['header'],
                rows=[dict(section=s, cells=r) if s else dict(cells=r) for r, s in zip(t['rows'], t['sections'])],
            )
        )

    # a table read twice (its first rows found as a band of their own over the same columns) is sent once
    def rows_of(t):
        return [tuple(r['cells']) for r in t['rows']]

    return [
        t
        for i, t in enumerate(found)
        if not any(
            j != i and len(rows_of(u)) > len(rows_of(t)) and set(rows_of(t)) <= set(rows_of(u))
            for j, u in enumerate(found)
        )
    ]
