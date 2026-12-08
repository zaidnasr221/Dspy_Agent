"""Rule 2.1 of the classification data rules (docs/adr/0001): where an article's own values are read first.

One order for the whole catalogue, at three granularities:
- a fact read inside one detail: a table cell, then a profile sheet, then the drawing (`fact_level`);
- a detail output across the catalogue: a table, then a profile sheet, then any other drawing (`output_level`);
- a page: the best output read on it (`page_levels`), for a value whose evidence names only its page.

A profile sheet is an article drawn alone (profile_2d) or any drawing on a page of profile drawings. When two
sources disagree the higher source (the lower level number) wins, with a question; two different values from the same level give no value
(null), with a question; values printed on one page are kept together (rule 7.2).
"""

TABLE, PROFILE_SHEET, DRAWING = 0, 1, 2

def fact_level(fact, sheets=frozenset()):
    """A fact read in a detail: a table cell (it has its column header), a fact about an occurrence drawn on a
    profile sheet (sheets: those occurrence ids), else a drawing."""
    if fact.get('source_header'):
        return TABLE
    subject = fact.get('canonical_subject_id') or fact.get('occurrence_id')
    return PROFILE_SHEET if subject in sheets else DRAWING

def output_level(output):
    """A detail output: an article table, a profile sheet (profile_2d, or on a page of profile drawings), else a
    drawing."""
    if output.get('view_type') == 'table':
        return TABLE
    return PROFILE_SHEET if output.get('view_type') == 'profile_2d' or output.get('profile_sheet') else DRAWING

def page_levels(outputs):
    """{page: the best level of an output read on it}."""
    levels = {}
    for output in outputs:
        levels[output['page']] = min(levels.get(output['page'], DRAWING), output_level(output))
    return levels
