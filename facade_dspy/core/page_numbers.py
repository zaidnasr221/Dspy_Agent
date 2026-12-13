"""Parse physical catalogue page selections."""

import argparse
import re
from bisect import bisect_left
from collections import defaultdict

# A printed page label: a number ('45'), a section page ('44.1') or a lettered one ('D-15'). Only a plain number
# takes part in the offset arithmetic; the others are matched as printed.
LABEL = r'\d{1,4}(?:\.\d{1,3})?|[A-Za-z]{1,3}-\d{1,4}'

def margin_page_number(lines):
    """Read a standalone page label in the top or bottom margin: the one plain number there, else the one label
    of another form ('44.1', 'D-15') when it stands alone (a date or version beside a number is no page)."""
    labels = {
        line['text'].strip()
        for line in lines
        if re.fullmatch(LABEL, line['text'].strip()) and (line['bbox'][3] <= 0.06 or line['bbox'][1] >= 0.94)
    }
    numbers = {label for label in labels if label.isdecimal()}
    found = numbers or labels
    return next(iter(found)) if len(found) == 1 else None

def infer_printed_pages(index):
    """Fill gaps between independently read labels with matching offsets."""
    rows = [dict(row) for row in index]
    for row in rows:
        if row.get('printed_page_source') == 'inferred':
            row.update(printed_page=None, printed_page_source=None)
    observations = {
        row['pdf_page']: int(str(row['printed_page']).strip())
        for row in rows
        if str(row.get('printed_page', '')).strip().isdecimal()
    }
    rejected = {
        page
        for page, label in observations.items()
        if 1900 <= label <= 2100 and any(other <= 999 for other in observations.values())
    }
    candidates = sorted(set(observations) - rejected)
    for left, middle, right in zip(candidates, candidates[1:], candidates[2:]):
        if observations[left] < observations[right] and not (
            observations[left] < observations[middle] < observations[right]
        ):
            # A label supported by an adjacent offset may start a new section.
            offset = middle - observations[middle]
            if offset not in (left - observations[left], right - observations[right]):
                rejected.add(middle)
    for row in rows:
        if row['pdf_page'] in rejected:
            observations.pop(row['pdf_page'], None)
            row.update(printed_page=None, printed_page_source=None)
    known = sorted(observations)
    for row in rows:
        # a label of another form ('2.0') between two plain numbers of one offset run is no page label
        if str(row.get('printed_page') or '').strip().isdecimal():
            continue
        physical = row['pdf_page']
        i = bisect_left(known, physical)
        if not 0 < i < len(known):
            continue
        before, after = known[i - 1 : i + 1]
        offset = before - observations[before]
        printed = physical - offset
        if offset == after - observations[after] and printed > 0:
            row.update(printed_page=str(printed), printed_page_source='inferred')
    return rows

def printed_page_resolver(index):
    """Resolve duplicate labels within the referring page's local offset run."""
    targets = defaultdict(list)
    exact = defaultdict(list)  # labels that are not plain numbers ('44.1', 'D-15'), as printed
    sections = {}
    section = 0
    previous_offset = None
    for row in sorted(index, key=lambda item: item['pdf_page']):
        label = str(row.get('printed_page') or '').strip()
        if not label.isdecimal():
            if label:
                exact[label.casefold()].append(row['pdf_page'])
            continue
        page = row['pdf_page']
        offset = page - int(label)
        if offset != previous_offset:
            section += 1
        sections[page] = section
        previous_offset = offset
        targets[int(label)].append(page)

    def resolve(label, from_page):
        """label: a printed page label as text or a number."""
        text = str(label).strip()
        if not text.isdecimal():
            pages = exact.get(text.casefold(), ())
            return pages[0] if len(pages) == 1 else None
        pages = targets.get(int(text), ())
        if len(pages) == 1:
            return pages[0]
        origin = sections.get(from_page)
        candidates = [page for page in pages if origin is not None and sections[page] == origin]
        return candidates[0] if len(candidates) == 1 else None

    return resolve

def page_numbers(value):
    """Parse physical page numbers and inclusive ranges in requested order."""
    pages = {}
    try:
        for item in value.split(','):
            first, separator, last = item.strip().partition('-')
            start = int(first)
            stop = int(last) if separator else start
            if not 1 <= start <= stop <= 2000:
                raise ValueError
            pages.update(dict.fromkeys(range(start, stop + 1)))
    except ValueError as error:
        raise argparse.ArgumentTypeError('Use page numbers or ranges such as 10-19,51') from error
    return list(pages)
