"""The catalogue's lengths in mm: one owner for the unit, from reading it to converting the published values.

1. The catalogue's base unit is read from a printed note on its first pages ("all dimensions in mm"), else the
   configured default (knowledge/catalogue_unit.json): `catalogue_unit`.
2. A length printed without a unit takes it, marked unit_source='catalogue' so it never reads as printed:
   `fill_units` (the export, on the measurements, before the article table and the deliverables are built).
3. Every published length is in mm: a printed unit is converted, a bare number of a length field takes the
   catalogue's unit: `in_mm`, `section_size` (the deliverables, on the values the measurements do not carry).

Applied after reading, so it is kept out of knowledge/ (whose files are part of every stage's reading contract):
changing it re-exports a run without reading it again.
"""

import re

from cwc_catalogue.postprocess.articles import field_name
from cwc_catalogue.postprocess.lengths import LENGTH_FIELDS, length_key
from cwc_catalogue.knowledge.numbers import alternatives, length_units, parse_length
from cwc_catalogue.knowledge.rules import knowledge
from cwc_catalogue.output.placement_values import _mm, _number

UNIT_PAGES = knowledge('catalogue_unit')['pages']
RANGE = re.compile(r'(\d+(?:[.,]\d+)?)\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*([a-zA-Z]+)?')
SECTION = re.compile(r'(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?')

def catalogue_unit(page_texts):
    """The catalogue's base length unit, read from a printed note such as "all dimensions in mm" on its first
    pages (knowledge/catalogue_unit.json); the configured default (mm) when none is printed.
    page_texts: {pdf_page: native text}. Returns (unit, pdf_page or None)."""
    config = knowledge('catalogue_unit')
    words = {name: unit for name, unit in config['unit_names'].items() if not name.startswith('_')}
    names = alternatives({unit for unit in length_units() if unit.isalpha()} | set(words))
    patterns = [
        re.compile(
            r'(?<!\w)' + r'\s*'.join(map(re.escape, marker.split('{unit}')[0].split())) + rf'\s*({names})(?!\w)',
            re.I,
        )
        for marker in config['markers']
    ]
    for page in sorted(p for p in page_texts if p <= config['pages']):
        for pattern in patterns:
            match = pattern.search(page_texts[page] or '')
            if match:
                unit = match[1].lower()
                return words.get(unit, unit), page
    return config['default'], None

def fill_units(measurements, unit, is_length):
    """A printed number of a length (is_length(measurement)) with no unit takes the catalogue's unit; a symbol
    such as 'd' stays as printed. Returns how many were filled."""
    filled = 0
    for measurement in measurements:
        value = measurement.get('value')
        numeric = length_key(value, unit) is not None  # a number, a range '6-7' or [6, 7]
        if numeric and is_length(measurement) and not (measurement.get('unit') or '').strip():
            measurement.update(unit=unit, unit_source='catalogue')
            filled += 1
    return filled

def fill_row_units(outputs, unit):
    """The catalogue's unit for every length the detail outputs carry with none printed (a table cell read as a
    size or depth), so the deliverables' sizes are in mm like the measurements' (fill_units). Returns how many."""
    filled = 0
    for output in outputs:
        for row in output['article_database']:
            for key, fact in [('depth', row.get('depth')), *(row.get('other') or {}).items()]:
                if fact and field_name(key) in LENGTH_FIELDS and not (fact.get('unit') or '').strip():
                    value = fact.get('value')
                    printed = isinstance(value, str) and re.search(r'[a-zA-Z]', value)  # '18.5mm': its own unit
                    if not printed and length_key(value, unit) is not None:  # a number or a range, not a rule
                        fact['unit'] = unit
                        filled += 1
    return filled

def in_mm(key, fact, unit):
    """A length in mm: a printed length unit is converted; a number printed without a unit takes the
    catalogue's unit when its field is a length. Other units (g/m, cm4, degrees), counts and codes stay as printed."""
    if not fact or fact.get('value') is None:
        return fact
    printed = (fact.get('unit') or '').strip().lower()
    if printed and printed not in length_units() or not printed and field_name(key) not in LENGTH_FIELDS:
        return fact
    values = fact['value'] if isinstance(fact['value'], list) else [fact['value']]
    if isinstance(fact['value'], str) and (span := RANGE.fullmatch(fact['value'].strip())):  # '12-15 cm'
        values, printed = [span[1], span[2]], (span[3] or printed).lower()
    # a value printing its own unit ('6 m') is read in it; a bare number in the printed or catalogue unit
    parsed = [parse_length(_number(v), printed or (None if re.search(r'[^\W\d_]', str(v)) else unit)) for v in values]
    if any(p is None for p in parsed):
        return fact
    mm = [round(p[0], 3) for p in parsed]
    return dict(fact, value=mm if len(values) > 1 or isinstance(fact['value'], list) else mm[0], unit='mm')

def section_size(text, unit='mm'):
    """A section size printed width x height ('20 x 16', '20x16 mm') as {"width": .., "height": ..} in mm."""
    found = SECTION.fullmatch(text.strip())
    if not found:
        return None
    sizes = [parse_length(v, found[3] or unit) for v in found.group(1, 2)]
    return None if None in sizes else dict(width=_mm(sizes[0][0]), height=_mm(sizes[1][0]))
