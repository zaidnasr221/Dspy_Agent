"""Conflicts in the review wording, so tests can state them as a reviewer reads them."""

import re

from cwc_catalogue.postprocess.conflicts import conflict_text

def conflict(line):
    """'field: a (p22) | b (p25, p30)' as a conflict record."""
    field, _, body = line.partition(': ')
    claims = []
    for part in body.split(' | '):
        value, pages = re.fullmatch(r'(.+?) \((p(?:\d+|\?)(?:, p(?:\d+|\?))*)\)', part, re.S).groups()
        claims.append(dict(value=value, pages=[int(n) for n in re.findall(r'p(\d+)', pages)]))
    return dict(field=field, claims=claims)

def texts(conflicts):
    return [conflict_text(c) for c in conflicts]
