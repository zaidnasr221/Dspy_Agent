"""Catalogue-wide article index and cross-page linking.

Article facts are spread over pages: a detail prints only a callout, while a table or a
profile sheet elsewhere gives its name, size, weight or variant. Linking is
deterministic (no model): IDs are normalised, a base ID is linked to a variant only when the detail
itself prints the variant's size, and every linked value keeps its source page.
"""

import re
from collections import defaultdict
from cwc_catalogue.postprocess.conflicts import is_ditto
from cwc_catalogue.postprocess.scope import is_blank

from cwc_catalogue.knowledge import rules
from cwc_catalogue.knowledge.numbers import NUMBER, alternatives, length_units, parse_length, printed_number
from cwc_catalogue.knowledge.fields import ARTICLE_FIELDS, PLACEMENT_FIELDS

VARIANT = re.compile(r'^(?P<base>.+?)-(?P<size>\d+(?:\.\d+)?)$')
INSTALLATION_FIELDS = set(PLACEMENT_FIELDS)
INSTALLATION_TERMS = {'spacing', 'pitch', 'offset', 'quantity', 'qty', 'count', 'fixing', 'installation'}
PORTABLE_MEASUREMENTS = {
    'depth',
    'width',
    'height',
    'thickness',
    'weight',
    'mass_per_length',  # the name every weight per metre is read by (field_names.json)
    'cross_sectional_area',
    'second_moment_of_area',
}
STANDARD_FIELDS = set(ARTICLE_FIELDS)
# Printed sizes: a unit word may be plural or spelled either way (knowledge/catalogue_unit.json unit_names).
# A bare 'in' is the inch only when no word follows it: '2 in x 3 in' is a size, '2 in each panel' is not.
_UNIT_WORDS = {
    name: unit for name, unit in rules.knowledge('catalogue_unit')['unit_names'].items() if not name.startswith('_')
}
assert set(_UNIT_WORDS.values()) <= set(length_units()), 'catalogue_unit.json unit_names must name read units'
_SIZE_UNITS = alternatives({unit for unit in length_units() if unit != 'in'} | set(_UNIT_WORDS))
SIZE_VALUE = rf'({NUMBER})\s*\(?\s*({_SIZE_UNITS}|in(?![^\S\n]*(?!x(?![^\W\d_]))[^\W\d_]))(?!\w)'

def size_mm(number, unit):
    """A printed size (SIZE_VALUE match) in mm."""
    return parse_length(number, _UNIT_WORDS.get(unit.lower(), unit))[0]

# The field of each name read, for the knowledge it was read with: a name is asked for once per field of each part
# while a catalogue is published. Kept with the knowledge it was made with (compared by identity), so other knowledge
# (a test changing it) is never served an old answer.
_FIELD_NAMES = {}

def field_name(text):
    if not isinstance(text, str):
        return _field_name(text)
    known = rules.knowledge('field_names')
    kept = _FIELD_NAMES.get(id(known))
    if not kept or kept[0] is not known:
        kept = _FIELD_NAMES[id(known)] = (known, rules.column_aliases(known), {})
    names = kept[2]
    if text not in names:
        names[text] = _field_name(text, kept[1])
    return names[text]

def clear_caches():
    """Forget the field names and table cells kept while a catalogue was published (called around each export)."""
    _FIELD_NAMES.clear()
    _CELLS.clear()

def _field_name(text, aliases=None):
    words = set(re.findall(r'[^\W\d_]+', rules.norm(text)))
    packing = set(rules.field_names('packing_unit')['packing_words'])
    counts = {'qty', 'quantity', 'per', *rules.field_names('quantity')['count_unit_words']}
    if words & packing and not words - packing - counts:
        return 'packing_unit'  # a count per pack ('Qty/VE'), never a quantity; 'Weight/pack' keeps its name
    name = re.sub(r'[\W_]+', '_', rules.norm(text)).strip('_')
    aliases = rules.column_aliases() if aliases is None else aliases
    while name in aliases and name != aliases[name]:
        name = aliases[name]
    return name

# A round thousand ('10 000', '<= 20 000') is printed like a spaced ID: alone it is an amount.
ROUND_THOUSAND = re.compile(r'[<>=≤≥~\s]*\d{1,3}[ \u00a0.,]000')

def article_column(header, headers, cells=()):
    """A bare Number column identifies articles in an item description/material schedule. Whatever its
    header ('SECTIONS', 'ACCESSORIES'), a column whose filled cells are mostly article IDs holds them too, unless
    its header says it is a column of something else (rules.OTHER_COLUMN)."""
    filled = [str(c) for c in cells if c]
    ids = sum(bool(rules.table_articles(c)[0]) and not ROUND_THOUSAND.fullmatch(c.strip()) for c in filled)
    return (
        rules.article_column(header)
        or (rules.norm(header) == 'number' and {'description', 'material'} <= {rules.norm(h) for h in headers})
        or (len(filled) >= 2 and 2 * ids > len(filled) and not rules.OTHER_COLUMN.search(str(header or '')))
    )

def _marked(table):
    """The columns the reader says name the parts under them (schema.Table.part_columns); None when it was not asked."""
    marked = table.get('part_columns')
    return None if marked is None else {rules.norm(name) for name in marked}

def part_column(header, page, table):
    """The name a column of article IDs prints for its parts ('Inner gasket'), or None. The reader says which columns
    do; in a reading made before it was asked, those whose header holds a word for a part (rules.PART_NAME). page, the
    page's text, must print the name - one the reader gave a column headed by a pictogram is none -: the whole header,
    or the last part of a joined one ('Thermal break / Inner gasket')."""
    marked = _marked(table)
    if marked is not None and rules.norm(header) not in marked:
        return None
    for name in (header, *reversed(re.split(r'\s+/\s+', header or ''))):
        if name and rules.norm(name) in page and not rules.article_column(name):
            if marked is not None or rules.PART_NAME.search(name):
                return name
    return None

def article_columns(table):
    """The article-ID columns of a table read from the page: by their header or their cells, or because the reader
    says the header names the parts under it."""
    columns, marked = table['columns'], _marked(table) or ()
    found = set()
    for i, header in enumerate(columns):
        cells = [r['cells'][i] for r in table['rows'] if i < len(r['cells'])]
        named = rules.norm(header) in marked and any(rules.table_articles(str(c))[0] for c in cells if c)
        if named or article_column(header, columns, cells):
            found.add(header)
    return found

def property_cells(table):
    headers = [cell['header'] for cell in table['fields']]
    own = rules.article_key(table.get('literal_article_id') or '')
    return (
        cell
        for cell in table['fields']
        if not article_column(cell['header'], headers)
        and own not in {rules.article_key(a) for a in rules.table_articles(str(cell['value'] or ''))[0]}
    )

# The property cells of each table, by field name: a part's fields are asked for one by one, and each would
# otherwise read every cell of every table again. Kept by table (with its number of cells, so a table changed
# since is read again).
_CELLS = {}

def _cells_by_field(table):
    fields = table.get('fields') or []
    kept = _CELLS.get(id(table))
    if kept and kept[0] is table and kept[1] is fields and kept[2] == len(fields):
        return kept[3]
    by_field = defaultdict(list)
    for cell in property_cells(table):
        by_field[field_name(cell['header'])].append(cell)
    _CELLS[id(table)] = (table, fields, len(fields), by_field)
    return by_field

def _printed(facts):
    """The facts printing a value of their own: a ditto mark repeats another one, a cell of dashes prints none."""
    return [fact for fact in facts if not is_ditto(fact.get('value')) and not is_blank(fact.get('value'))]

def _facts(record, field):
    field = field_name(field)
    if field in {'material', 'finish', 'color'}:
        return _printed(record.get(field + '_observations') or [])
    if field in STANDARD_FIELDS:
        return _printed(record.get(field) or [])
    facts = [m for m in record.get('measurements', []) if field_name(m['property']) == field]
    facts += [
        dict(
            value=cell['value'],
            unit=cell.get('unit'),
            provenance=table['provenance'],
            source_header=cell['header'],
            footnotes=table.get('footnotes', []),
            condition=table.get('title') if field in INSTALLATION_FIELDS else None,  # the setting its title names
        )
        for table in record.get('table_observations', [])
        for cell in _cells_by_field(table).get(field, ())
        if cell['value'] is not None
    ]
    return _printed(facts)

def _own_other_fields(record):
    fields = {field_name(m['property']) for m in record.get('measurements', [])}
    fields.update(field for table in record.get('table_observations', []) for field in _cells_by_field(table))
    return fields - STANDARD_FIELDS

def article_base(value):
    """Return the normalized base ID and its printed variant suffix, if any."""
    key = rules.article_key(value) if value else None
    if not key:
        return None, None
    match = VARIANT.match(key)
    return (match['base'], match['size']) if match else (key, None)

def _pages(record):
    pages = {o['provenance']['pdf_page'] for o in record.get('occurrences', [])}
    pages |= {t['provenance']['pdf_page'] for t in record.get('table_observations', [])}
    return sorted(pages)

def build_index(article_database):
    """Index keyed by normalised article ID: names, every field value with its page, pages seen, variants."""
    index = {}
    variants = defaultdict(list)
    for record in article_database:
        key = rules.article_key(record['profile_id']) if record.get('profile_id') else None
        if not key:
            continue
        entry = index.setdefault(
            key,
            dict(
                profile_id=record['profile_id'],
                properties={},
                seen_on=[],
                variants=[],
                record_ids=[],
            ),
        )
        entry['record_ids'].append(record['record_id'])
        entry['seen_on'] = sorted(set(entry['seen_on']) | set(_pages(record)))
        for field in sorted(STANDARD_FIELDS | _own_other_fields(record)):
            for fact in _facts(record, field):
                portable = not INSTALLATION_TERMS.intersection(re.findall(r'[a-z]+', field)) and (
                    field in STANDARD_FIELDS or field in PORTABLE_MEASUREMENTS or fact.get('source_header')
                )
                entry['properties'].setdefault(field, []).append(
                    dict(fact, page=(fact.get('provenance') or {}).get('pdf_page'), portable=bool(portable))
                )
        base, size = article_base(record['profile_id'])
        if size:
            variants[base].append(dict(key=key, size=size))
    for base, items in variants.items():
        if base in index:
            index[base]['variants'] = sorted({i['key'] for i in items})
    return index

def _printed_sizes(record):
    article = rules.article_key(record['profile_id'])
    pattern = re.compile(r'(?<![\w.-])' + re.escape(article) + r'(?:\s*[:=]?\s*\(\s*|\s*[:=]?\s+)' + SIZE_VALUE, re.I)
    texts = [
        re.sub(r'(?<=\d)[ \u00a0]+(?=\d{3}(?![\d.,]))', '', o.get(field) or '')
        for o in record.get('occurrences', [])
        for field in ('label', 'callout')
    ]
    sizes = {size_mm(size, unit) for text in texts for size, unit in pattern.findall(text)}
    if not sizes:
        for occurrence in record.get('occurrences', []):
            if occurrence.get('article_id') and rules.article_key(occurrence['article_id']) == article:
                sizes.update(
                    size_mm(value, unit)
                    for field in ('callout', 'label')
                    for value, unit in re.findall(SIZE_VALUE, occurrence.get(field) or '', re.I)
                )
    return sizes

def link(article_database, index):
    """Attach cross-page facts to every article record. A base ID printed in a detail is linked to one
    variant only when the detail prints that variant's size; otherwise all variants are candidates and
    the link stays unresolved. Returns (records, issues)."""
    issues = []
    for record in article_database:
        record.setdefault('linked', [])
        record.setdefault('link_status', 'no_article_id')
        if not record.get('profile_id'):
            continue
        key = rules.article_key(record['profile_id'])
        entry = index.get(key)
        own = set(entry['record_ids']) if entry else set()
        other_pages = [p for p in (entry['seen_on'] if entry else []) if p not in _pages(record)]
        record['link_status'] = 'linked' if other_pages else 'single_source'
        if entry and other_pages:
            record['linked'].append(
                dict(article_key=key, pages=other_pages, record_ids=sorted(own - {record['record_id']}))
            )
        base, size = article_base(record['profile_id'])
        candidates = (index.get(base) or {}).get('variants', []) if not size else []
        if candidates:
            sizes_by_occurrence = [
                _printed_sizes(dict(record, occurrences=[occurrence])) for occurrence in record.get('occurrences', [])
            ]
            sizes = set.intersection(*sizes_by_occurrence) if sizes_by_occurrence else set()
            chosen = [
                c for c in candidates if article_base(c)[1] and float(printed_number(article_base(c)[1])) in sizes
            ]
            if len(chosen) == 1:
                target = index[chosen[0]]
                record['linked'].append(
                    dict(
                        article_key=chosen[0],
                        pages=target['seen_on'],
                        basis='printed_size',
                        record_ids=target['record_ids'],
                    )
                )
                record['link_status'] = 'linked_variant'
            else:
                record['link_status'] = 'variant_unresolved'
                record['variant_candidates'] = candidates
                issues.append(
                    dict(
                        category='article_variant_unresolved',
                        article_id=record['profile_id'],
                        candidates=candidates,
                        pages=_pages(record),
                    )
                )
    return article_database, issues

def linked_id(record, index):
    """The profile_id the part is published under: the one variant its printed size matches ('A100' drawn with
    11.5 is 'A100-11.5'); otherwise its own ID, the base when no variant or several match (a question)."""
    if record.get('link_status') == 'linked_variant':
        return next(index[k['article_key']]['profile_id'] for k in record['linked'] if k.get('basis') == 'printed_size')
    return record.get('profile_id')

def for_occurrence(record, occurrence, index):
    """Resolve a base article's variant using only this drawing's evidence."""
    if not record.get('profile_id'):
        return record
    scoped = dict(record, occurrences=[occurrence], linked=[])
    scoped.pop('variant_candidates', None)
    link([scoped], index)
    tables = scoped.get('table_observations') or []
    dimensions = [_table_sizes(table) for table in tables]
    occurrence_sizes = [(o, _printed_sizes(dict(record, occurrences=[o]))) for o in record.get('occurrences', [])]
    variant_sizes = [*dimensions, *(sizes for _, sizes in occurrence_sizes)]
    if len({frozenset(sizes) for sizes in variant_sizes if sizes}) <= 1:
        return scoped
    printed = _printed_sizes(scoped)
    keep = [table for table, sizes in zip(tables, dimensions) if not sizes or len(printed) == 1 and sizes == printed]
    excluded = [table['provenance'] for table in tables if table not in keep]
    scoped['table_observations'] = keep
    excluded_owners = {
        o['canonical_id']
        for o, sizes in occurrence_sizes
        if o.get('canonical_id') and o is not occurrence and sizes != printed
    }
    scoped['_excluded_variant_owners'] = excluded_owners
    for field in (
        'depth',
        'edge_spacing',
        'spacing',
        'quantity',
        'measurements',
        'material_observations',
        'finish_observations',
        'color_observations',
    ):
        scoped[field] = [
            fact
            for fact in scoped.get(field, [])
            if fact.get('provenance') not in excluded
            and (fact.get('canonical_subject_id') or fact.get('occurrence_id')) not in excluded_owners
        ]
    if len(printed) != 1 or not any(sizes == printed for sizes in variant_sizes):
        scoped['link_status'] = 'variant_unresolved'
        scoped['variant_candidates'] = [
            f'{record["profile_id"]} {size:g} mm' for size in sorted(set().union(*variant_sizes))
        ]
    return scoped

def _table_sizes(table):
    dimensions = set()
    size_headers = {
        field_name(name)
        for name in ('shape', 'printed_size', 'description', 'size', 'depth', 'profile_depth', 'article_depth')
    }
    for cell in table['fields']:
        header = field_name(cell['header'])
        value = str(cell.get('value') or '')
        if header not in size_headers:
            continue
        if cell.get('unit') and (parsed := parse_length(value, cell['unit'])):
            dimensions.add(parsed[0])
        dimensions.update(size_mm(number, unit) for number, unit in re.findall(SIZE_VALUE, value, re.I))
    return dimensions

def linked_facts(record, index, field):
    """Facts for one field from the record itself, then from linked records on other pages (with pages)."""
    field = field_name(field)
    facts = list(_facts(record, field))
    if field in INSTALLATION_FIELDS:
        return facts
    for link in record.get('linked', []):
        entry = index.get(link['article_key'])
        if entry:
            facts += [
                dict(f, linked_from=link['article_key'])
                for f in entry['properties'].get(field, [])
                if f.get('page') in link['pages']
                and f.get('portable')
                and (f.get('canonical_subject_id') or f.get('occurrence_id'))
                not in record.get('_excluded_variant_owners', ())
            ]
    return facts

def other_fields(record, index):
    fields = _own_other_fields(record)
    for link in record.get('linked', []):
        fields.update(
            field
            for field, facts in index[link['article_key']]['properties'].items()
            if any(f.get('portable') and f.get('page') in link['pages'] for f in facts)
        )
    return sorted(fields - STANDARD_FIELDS)
