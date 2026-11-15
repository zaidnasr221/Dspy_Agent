"""Parse physical catalogue page selections."""
import argparse
from bisect import bisect_left
from collections import defaultdict


def margin_page_number(lines):
    """Read a standalone numeric label in the top or bottom margin."""
    labels = {line['text'].strip() for line in lines
              if line['text'].strip().isdecimal()
              and (line['bbox'][3] <= .06 or line['bbox'][1] >= .94)}
    return next(iter(labels)) if len(labels) == 1 else None


def infer_printed_pages(index):
    """Fill gaps between independently read labels with matching offsets."""
    rows = [dict(row) for row in index]
    for row in rows:
        if row.get('printed_page_source') == 'inferred':
            row.update(printed_page=None, printed_page_source=None)
    observations = {row['pdf_page']: int(str(row['printed_page']).strip()) for row in rows
                    if str(row.get('printed_page', '')).strip().isdecimal()}
    known = sorted(observations)
    for row in rows:
        if row.get('printed_page') is not None:
            continue
        physical = row['pdf_page']
        i = bisect_left(known, physical)
        if not 0 < i < len(known):
            continue
        before, after = known[i - 1:i + 1]
        offset = before - observations[before]
        printed = physical - offset
        if offset == after - observations[after] and printed > 0:
            row.update(printed_page=str(printed), printed_page_source='inferred')
    return rows


def printed_page_map(index):
    """Map unambiguous printed numeric labels to physical pages."""
    targets = defaultdict(set)
    for record in index:
        label = str(record.get('printed_page') or '').strip()
        if label.isdecimal():
            targets[int(label)].add(record['pdf_page'])
    return {number: next(iter(pages)) for number, pages in targets.items() if len(pages) == 1}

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
