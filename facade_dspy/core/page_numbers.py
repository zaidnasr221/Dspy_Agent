"""Parse physical catalogue page selections."""
import argparse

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
