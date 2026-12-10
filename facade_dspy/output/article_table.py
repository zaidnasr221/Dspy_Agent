"""Build the article table from saved facts."""

from collections import defaultdict
import json
import re

from facade_dspy.catalogue.articles import field_name
from facade_dspy.catalogue.conflicts import find_conflict, is_ditto, merge_conflicts
from facade_dspy.output.questions import question
from facade_dspy.output.placement_values import placement, printed_values
from facade_dspy.catalogue.lengths import is_repeat_span
from facade_dspy.knowledge.rules import knowledge
from facade_dspy.catalogue.edge_spacing import as_printed, edge_ends, edge_limits, edge_to_centre
from facade_dspy.knowledge.numbers import count_token, cued_lengths, length_units, parse_length, printed_count
from facade_dspy.catalogue.deliverables import joined_counts, nonnumeric_depth
from facade_dspy.catalogue.source_order import output_level
from facade_dspy.catalogue.scope import count_range
from facade_dspy.knowledge.fields import MEASURED_FIELDS

NOTATION = knowledge('spacing_notation')
ALIASES = {
    alias: rail for rail, aliases in (NOTATION['rail_aliases'] | NOTATION['member_rails']).items() for alias in aliases
}
RAIL_MATCHERS = [
    (re.compile(r'(?<!\w)' + re.escape(alias) + r'(?!\w)'), rail)
    for alias, rail in sorted(ALIASES.items(), key=lambda item: -len(item[0]))
]
MEMBER_MATCHERS = [(pattern, rail) for pattern, rail in RAIL_MATCHERS if rail in NOTATION['member_rails']]
FIELDS = set(MEASURED_FIELDS)
BOUNDS = {'minimum': 'min', 'maximum': 'max', 'exact': 'exact', 'approx': 'approx'}

def _cue(key):
    patterns = []
    for phrase in sorted(NOTATION[key], key=len, reverse=True):
        if '{n}' in phrase:
            patterns.append(re.escape(phrase).replace(re.escape('{n}'), r'\s*\d+(?:[.,]\d+)?\s*'))
        else:
            words = re.findall(r'\w+', phrase)
            patterns.append(r'(?<!\w)' + r'[^\w]+'.join(map(re.escape, words)) + r'(?!\w)')
    return re.compile('|'.join(patterns), re.I)

END_CONDITION = _cue('end_words')
RAIL_CONDITION = _cue('rail_condition_markers')
OFFSET_PROPERTY = _cue('offset_markers')
DIMENSION_NOTE = _cue('dimension_note_markers')
PER_SIDE = _cue('per_side_markers')
BOTH_ENDS = _cue('both_ends_markers')
RAIL_SCOPE = _cue('rail_scope_markers')

def _count_pattern(markers):
    patterns = []
    for marker in markers:
        if marker.count('{n}') != 1:
            continue
        pattern = re.escape(marker).replace(r'\ ', r'\s*')
        patterns.append(pattern.replace(re.escape('{n}'), f'({count_token()})'))
    return re.compile(r'\s*(?:' + '|'.join(patterns or ['(?!)']) + r')\s*', re.I)

COUNT = _count_pattern(NOTATION['count_markers'])
PANEL_COUNT = _count_pattern(NOTATION['panel_count_markers'])
APPROX_COUNT = _count_pattern([marker + ' {n}' for marker in NOTATION['approximate_markers']])

def _page(fact):
    return fact.get('provenance', {}).get('pdf_page')

def _pages(fact):
    pages = {_page(fact)}
    evidence = fact.get('evidence')
    if isinstance(evidence, list):
        pages.update(ref.get('page') for ref in evidence)
    pages.discard(None)
    return pages

def _mm(value, unit):
    """A printed length in mm, or a printed range [min, max] in mm; None when it is not one (a rule)."""
    if isinstance(value, list):
        limits = [_mm(v, unit) for v in value] if len(value) == 2 else [None]
        return None if None in limits else limits
    parsed = parse_length(value, unit)
    return parsed[0] if parsed is not None else None

def _bound(fact):
    parsed = parse_length(fact.get('value'), fact.get('unit'))
    if parsed and parsed[1] == 'approx':
        return 'approx'
    if APPROX_COUNT.fullmatch(str(fact.get('value'))):
        return 'approx'
    quote = parse_length(fact.get('evidence'), fact.get('unit')) if fact.get('evidence') else None
    if quote and quote[1] == 'approx' and parsed and quote[0] == parsed[0]:
        return 'approx'
    return BOUNDS.get(fact.get('bound') or (parsed[1] if parsed else None) or 'exact')

def _pick(row, name, candidates, key=lambda value, fact: value):
    """The first (value, fact); None, with the conflict on the row, when another candidate differs by key."""
    if not candidates:
        return None
    if any(key(*other) != key(*candidates[0]) for other in candidates[1:]):
        conflict = find_conflict(name, [(dict(source, value=value), _page(source)) for value, source in candidates])
        if conflict:
            row['conflicts'].append(conflict)
            return None
    return candidates[0]

def _edges(row, facts):
    slots = defaultdict(list)
    expressions = defaultdict(list)
    for fact in facts:
        if fact.get('_offset_conflicts'):
            for conflict in fact['_offset_conflicts']:
                if conflict not in row['conflicts']:
                    row['conflicts'].append(conflict)
            continue
        reference = as_printed(fact.get('edge_reference'))
        value = fact['value']
        # No rail end shown: the value applies to both ends.
        ends = edge_ends(reference)
        bound = _bound(fact)
        limits = (
            [('min', value[0]), ('max', value[1])]
            if (fact.get('bound') == 'interval' and isinstance(value, list) and len(value) == 2)
            else [(b, value) for b in (('min', 'max') if bound in ('exact', 'approx') else (bound,)) if b]
        )
        offset = reference.get('offset') if reference.get('measured_from') == 'dimension_line' else None
        # a rule keeps its printed offset ('d/2 + 30'); as_printed gives a dimension line with none an offset of 0
        offset_text = f' {"-" if offset < 0 else "+"} {abs(offset):g}' if type(offset) in (int, float) else ''
        # The edge_spacing calculation; what it cannot resolve stays a printed rule. An interval's
        # two limits are resolved together, as in article_db.
        interval = fact.get('bound') == 'interval' and isinstance(value, list) and len(value) == 2
        together = edge_limits([p for _, p in limits], fact.get('unit'), reference) if interval else None
        for end in ends:
            prefix = 'edge_spacing_' + end
            for i, (limit, printed) in enumerate(limits):
                name = prefix + '_' + limit
                result = together[i] if interval and together else None
                if not interval:
                    result = edge_to_centre(printed, fact.get('unit'), reference)
                if result is None:
                    expressions[name].append((str(printed) + offset_text, fact))
                    continue
                slots[name].append((result['value'], fact))
    rules = {}
    for end in ('x0', 'x1'):
        names = [f'edge_spacing_{end}_{bound}' for bound in ('min', 'max')]
        limits = []
        end_rules = []
        for name in names:
            value = (_pick(row, name, slots[name] + expressions[name]) or (None,))[0]
            limits.append(value if isinstance(value, (float, int)) else None)
            end_rules.append(value if isinstance(value, str) else None)
        row['edge_spacing'][end] = limits if any(value is not None for value in limits) else None
        rules[end] = end_rules if any(rule is not None for rule in end_rules) else None
    if any(rule is not None for rule in rules.values()):
        row['edge_spacing_rule'] = rules

def _quantity(fact):
    value = fact['value']
    if isinstance(value, list):  # a printed range of counts ('2-4'): [min, max], or a rule when not counts
        counts = [None if v is None else _quantity(dict(fact, value=v)) for v in value]
        return counts if len(counts) == 2 and all(c is None or isinstance(c, (int, float)) for c in counts) else None
    if isinstance(value, (float, int)) and int(value) == value:
        return int(value)
    if found := count_range(value):  # '2-4 per side' is the range [2, 4]
        return found[0]
    match = COUNT.fullmatch(str(value)) or APPROX_COUNT.fullmatch(str(value))
    if match:
        return printed_count(next(group for group in match.groups() if group is not None))
    return printed_count(str(value))

def _numeric_or_rule(fact, value):
    return (str(fact['value']) if value is None else value), fact

def _same_fact(value, fact):
    return value, _bound(fact), fact.get('per')

def _article_conflicts(article):
    """The catalogue's conflicts on table fields, grouped by field; a printed repeat span ('n.d') is not a
    spacing, so it is no side of a spacing conflict."""
    by_field = defaultdict(list)
    for conflict in article.get('conflicts', []):
        if conflict['field'] in FIELDS - {'depth'}:
            by_field[conflict['field']].append(conflict)
    for field, conflicts in by_field.items():
        for conflict in conflicts:
            claims = [c for c in conflict['claims'] if field != 'spacing' or not is_repeat_span(c['value'])]
            for merged in merge_conflicts([dict(field=field, claims=claims)]):
                yield field, merged

def _hide_conflicted_values(row, article, own_fields=()):
    """Article-level conflicts hide a row's value, except for a per-rail field the row computed from its own
    rail facts: one article value cannot hold several rails, so a conflict between rails is not a conflict in
    this row, and a conflict within the row's own facts is found by the row itself."""
    for field, conflict in _article_conflicts(article):
        if field in own_fields:
            continue
        if conflict not in row['conflicts']:
            row['conflicts'].append(conflict)
        row[field] = None
        for sibling in ('rule', 'bound', 'per', 'source'):
            key = f'{field}_{sibling}'
            if key in row:
                row[key] = None

def _record(article, rail, condition, facts):
    row = dict(
        profile_id=article['profile_id'],
        profile_role=article['profile_role'],
        detail_id=None,
        rail=rail,
        condition=condition,
        edge_spacing=dict(x0=None, x1=None),
        spacing=None,
        spacing_bound=None,
        quantity=None,
        quantity_bound=None,
        quantity_per=None,
        edge_spacing_rule=None,
        spacing_rule=None,
        spacing_span_rule=None,
        quantity_rule=None,
        conflicts=[],
        pages=[],
        evidence=[],
    )
    by_field = defaultdict(list)
    for fact in facts:
        by_field[field_name(fact['property'])].append(fact)
    # An article with no rail or condition facts has an empty row: its values (with their condition and rail end)
    # are placements of their own (placement_values.printed_values); article_db's edge is already end-to-centre.
    own_fields = {field for field in ('edge_spacing', 'spacing', 'quantity') if by_field[field]}
    pages = {item['page'] for item in article.get('occurrences', []) if item.get('page') is not None}
    for values in by_field.values():
        for fact in values:
            pages.update(_pages(fact))
            pages.update(fact.get('_offset_pages', ()))
    row['pages'] = sorted(pages)
    _edges(row, by_field['edge_spacing'])
    spans = [f for f in by_field['spacing'] if is_repeat_span(f['value'])]
    spans.extend(by_field['spacing_span'])
    row['spacing_span_rule'] = next((str(f['value']) for f in spans if f['value'] is not None), None)
    spacing = [_numeric_or_rule(f, _mm(f['value'], f.get('unit'))) for f in by_field['spacing'] if f not in spans]
    selected = _pick(row, 'spacing', spacing, _same_fact)
    if selected is not None:
        value, fact = selected
        if isinstance(value, str):
            row['spacing_rule'] = value
        else:
            row['spacing'], row['spacing_bound'] = value, _bound(fact)
    quantity = _pick(row, 'quantity', [_numeric_or_rule(f, _quantity(f)) for f in by_field['quantity']], _same_fact)
    if quantity is not None:
        value, fact = quantity
        rule = value if isinstance(value, str) and not joined_counts(value) else None  # '2 | 4': counts
        row['quantity'] = None if rule is not None else value
        found = count_range(fact['value'])  # '2-4 per side': what the range is per is in the text
        row['quantity_bound'], row['quantity_per'] = _bound(fact), fact.get('per') or (found and found[1])
        if rule is not None:
            row['quantity_bound'] = None
            row['quantity_rule'] = rule
    _hide_conflicted_values(row, article, own_fields)
    row['conflicts'] = merge_conflicts(row['conflicts'])
    return row

def _shared_fixation_fact(fact, article_ids, fixation_subjects):
    quote = fact.get('evidence') or ''
    if article_ids.search(quote):
        return None
    if (
        fact.get('canonical_subject_id') in fixation_subjects
        and field_name(fact['property']) == 'quantity'
        and _quantity(fact) is not None
    ):
        return dict(fact, per='side')
    if not PER_SIDE.search(quote):
        return None
    synonyms = NOTATION['fixation_point_words']
    terms = '|'.join(r'\s+'.join(map(re.escape, term.split())) for term in synonyms)
    for marker_key, bound in (('minimum_markers', 'minimum'), ('maximum_markers', 'maximum')):
        markers = '|'.join(map(re.escape, NOTATION[marker_key]))
        match = re.search(rf'(?<!\w)(?:{markers})\s*({count_token()})\s+(?:{terms})s?\b', quote, re.I)
        if match:
            return dict(fact, property='quantity', value=printed_count(match[1]), bound=bound, per='side', rail=None)
    return None

def _fixation_rows(facts, rails):
    groups = defaultdict(list)
    for fact in facts:
        page = _page(fact)
        condition = _condition(_group_condition(fact))
        scoped = _rail(fact.get('rail'))
        matched = False
        for (target_page, target_condition, rail), label in rails.items():
            if (
                page == target_page
                and (condition is None or condition == target_condition)
                and scoped in (None, 'all_rails', rail)
            ):
                groups[page, target_condition, rail, label].append(fact)
                matched = True
        if not matched:
            groups[page, condition, None, _group_condition(fact)].append(fact)
    for (page, _, rail, label), items in groups.items():
        row = _record(dict(profile_id=None, profile_role='fixation_point'), rail, label, items)
        row['evidence'] = list(dict.fromkeys(f['evidence'] for f in items if f.get('evidence')))
        yield row

def _condition(text):
    return ' '.join(text.lower().split()) if text else None

ALL_SIDES = re.compile('|'.join(knowledge('scope_rules')['all_sides_patterns']), re.I)

def _rail(text):
    if not text or not text.strip():
        return None
    normalized = _condition(text)
    if normalized in ALIASES:
        return ALIASES[normalized]
    if ALL_SIDES.search(normalized):
        return 'all_rails'
    return next((rail for pattern, rail in RAIL_MATCHERS if pattern.search(normalized)), text)

def _group_condition(fact):
    text = fact.get('condition')
    if not text:
        return None
    for heading in sorted(NOTATION['condition_headings'], key=len, reverse=True):
        match = re.search(r'(?<!\w)' + re.escape(heading) + r'(?!\w)', text, re.I)
        if match:
            return match[0]
    if _rail(fact.get('rail')) == 'all_rails' and RAIL_SCOPE.search(text):
        return None
    if field_name(fact['property']) == 'quantity' and fact.get('per') == 'side' and not fact.get('rail'):
        if PER_SIDE.search(text):
            return None
    parts = [END_CONDITION.sub('', part).strip(' ,:-') for part in text.split(';')]
    return (
        '; '.join(
            part for part in parts if part and not RAIL_CONDITION.fullmatch(part) and not DIMENSION_NOTE.search(part)
        )
        or None
    )

def _side_quantity(fact, field):
    return field == 'quantity' and (
        _condition(fact.get('per')) in NOTATION['per_side_units']
        or PER_SIDE.search(fact.get('per') or '') is not None
        or (
            not fact.get('per')
            and any(PER_SIDE.search(str(fact.get(key) or '')) for key in ('condition', 'evidence', 'value'))
        )
    )

def _member_rail(fact):
    """An edge value without a rail whose quote names one member and both its ends belongs to that member."""
    quote = _condition(fact.get('evidence') or str(fact['value'])) or ''
    members = {rail for pattern, rail in MEMBER_MATCHERS if pattern.search(quote)}
    if len(members) == 1 and BOTH_ENDS.search(quote):
        return dict(fact, rail=next(iter(members)), evidence=fact.get('evidence') or str(fact['value']))
    return fact

def is_offset_fact(fact):
    return bool(
        fact.get('canonical_subject_id')
        and field_name(fact['property']) not in FIELDS
        and _rail(fact.get('rail'))
        and (OFFSET_PROPERTY.search(fact['property']) or OFFSET_PROPERTY.search(fact.get('evidence') or ''))
    )

def link_edge_offsets(measurements, article_of):
    """Link an offset printed on its own ("toggle offset 30") to the edge_spacing values of the same article,
    page and rail, once, before article_db and the article table are built, so both use the same offset.
    article_of: occurrence id -> article key. Returns new facts; the inputs are not changed.
    An edge value for all rails is linked by the table per rail; article_db gets offset_per_rail and leaves
    it unresolved, since one value cannot carry several rails' offsets. A value measured to a dimension line
    with no offset printed keeps no offset: its E/C is the printed value (edge_spacing.as_printed), and it gives
    no depth (rule 5.3)."""
    offsets = defaultdict(list)
    for fact in measurements:
        subject = fact.get('canonical_subject_id')
        if not is_ditto(fact.get('value')) and is_offset_fact(fact):
            offsets[article_of.get(subject, subject), _page(fact)].append(fact)
    linked = []
    for fact in measurements:
        subject = fact.get('canonical_subject_id')
        if subject and field_name(fact['property']) == 'edge_spacing' and not is_ditto(fact.get('value')):
            found = offsets[article_of.get(subject, subject), _page(fact)]
            rail = _rail(fact.get('rail') or _member_rail(fact).get('rail'))
            if rail == 'all_rails':
                if found and (fact.get('edge_reference') or {}).get('offset') is None:
                    fact = dict(fact, offset_per_rail=True)
            elif rail is not None:
                found = [o for o in found if _condition(_rail(o['rail'])) == _condition(rail)]
                fact = _linked_edge_offset(fact, found)
        linked.append(fact)
    return linked

def _linked_edge_offset(fact, offsets):
    reference = fact.get('edge_reference') or {}
    if reference.get('offset') is not None or not offsets:
        return fact
    options = {}
    for offset in offsets:
        value = _mm(offset['value'], offset.get('unit'))
        if value is not None:
            options.setdefault(value, offset)
    if len(options) == 1:
        value, source = next(iter(options.items()))
        return dict(
            fact,
            edge_reference=dict(reference, measured_from='dimension_line', offset=value, offset_unit='mm'),
            _offset_pages=_pages(source),
        )
    if len(options) > 1:
        conflict = find_conflict(
            'edge_spacing_offset',
            [(dict(source, value=value, unit=None), _page(source)) for value, source in options.items()],
        )
        return dict(fact, _offset_conflicts=[conflict])
    return fact

def _resolve_spacing(row, facts, links, definitions):
    symbol = row['spacing_rule']
    if symbol is None:
        return
    pages = {_page(fact) for fact in facts if field_name(fact['property']) == 'spacing' and fact['value'] == symbol}
    pattern = re.compile(r'(?<![\w./])' + re.escape(symbol) + r'(?![\w./])')
    targets = {
        page
        for link in links
        if link['from_page'] in pages
        and link.get('status') == 'resolved'
        and pattern.search(link.get('definition_note', ''))
        for page in link['target_pages']
    }
    if len(targets) != 1:
        return
    page = next(iter(targets))
    options = definitions.get((page, symbol), [])
    matching = {
        (value, bound) for value, bound, condition in options if _condition(condition) == _condition(row['condition'])
    }
    if len(matching) == 1:
        row['spacing'], row['spacing_bound'] = next(iter(matching))
        row['spacing_rule'] = f'{symbol} (p{page})'
        row['pages'] = sorted(set(row['pages']) | {page})
    elif len(options) > 1:
        # Its value depends on a condition this row does not print: the symbol as printed, and the page.
        if any(condition for _, _, condition in options):
            row['spacing_rule'] = f'{symbol} (see p{page})'
            row['pages'] = sorted(set(row['pages']) | {page})

def _rule_symbols(row):
    """Single-letter symbols printed in a row's spacing or edge rules ('d', 'd/2 + 30', 'n.d')."""
    texts = [row.get('spacing_rule'), row.get('spacing_span_rule')]
    rules_ = row.get('edge_spacing_rule') or {}
    for end in ('x0', 'x1'):
        texts.extend(rules_.get(end) or ())
    found = set()
    for text in filter(None, texts):
        found.update(token for token in re.findall(r'(?<![A-Za-z])[A-Za-z](?![A-Za-z])', str(text)))
    return found

def symbol_definitions(rows, reference_links, transcription):
    """For each symbol used in the table, the printed definition, formula and printed values found on the
    pages that use it and the pages they reference. Verbatim text only; nothing is evaluated."""
    cues = knowledge('scope_rules')['definition_cues']
    cue = re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(c) for c in cues) + r')(?!\w)', re.I)
    texts = defaultdict(list)
    for span in transcription:
        page = (span.get('provenance') or {}).get('pdf_page')
        text = ' '.join(str(span.get('text') or '').split())
        if page is not None and text and text not in texts[page]:
            texts[page].append(text)
    links = defaultdict(set)
    for link in reference_links:
        if link.get('status') == 'resolved':
            links[link['from_page']].update(link.get('target_pages') or ())
    used = defaultdict(set)
    for row in rows:
        for symbol in _rule_symbols(row):
            used[symbol].update(row['pages'])
    result = []
    for symbol in sorted(used):
        token = re.compile(r'(?<![A-Za-z])' + re.escape(symbol) + r'(?![A-Za-z])')
        value = re.compile(r'^\s*' + re.escape(symbol) + r'\s*=\s*[\d.,]+\s*[A-Za-z]*\s*$')
        candidates = sorted(used[symbol] | {t for p in used[symbol] for t in links[p]})
        entry = dict(
            symbol=symbol,
            used_on_pages=sorted(used[symbol]),
            defined_on_pages=[],
            definition=[],
            formulas=[],
            printed_values=[],
            related_notes=[],
        )
        for page in candidates:
            hit = False
            for text in texts[page]:
                if not token.search(text):
                    continue
                if value.match(text):
                    entry['printed_values'].append(text)
                    hit = True
                elif cue.search(text) and len(text) > 15:
                    entry['definition'].append(text)
                    hit = True
                elif '=' in text and re.search(r'[/*·×÷^]', text):
                    entry['formulas'].append(text)
                    hit = True
            if hit:
                entry['defined_on_pages'].append(page)
                letters = {l for f in entry['formulas'] for l in re.findall(r'(?<![A-Za-z])[A-Z](?![a-z])', f)}
                for text in texts[page]:
                    if re.match(r'^[A-Z]\s+is\s', text) and text[0] in letters and text not in entry['related_notes']:
                        entry['related_notes'].append(text)
        if entry['defined_on_pages']:
            result.append(entry)
    return result

def _measurement_facts(article_db, measurements):
    """Measurement facts indexed for the article rows: per occurrence, offsets per subject, spacing
    definitions per page and datum, and facts shared by several fixations."""
    by_occurrence = defaultdict(list)
    offset_facts = defaultdict(list)
    definitions = defaultdict(list)
    shared_fixations = []
    ids = '|'.join(re.escape(a['profile_id']) for a in article_db['articles'] if a['profile_id'])
    article_ids = re.compile(rf'(?<!\w)(?:{ids or "(?!)"})(?!\w)', re.I)
    fixation_subjects = {
        o.get('occurrence_id')
        for a in article_db['articles']
        if a['profile_role'] == 'fixation_point'
        for o in a.get('occurrences', [])
        if o.get('occurrence_id')
    }
    for fact in measurements:
        if is_ditto(fact.get('value')):
            continue
        subject = fact.get('canonical_subject_id')
        field = field_name(fact['property'])
        if (
            field in ('spacing', 'edge_spacing', 'depth')
            and fact.get('unit')
            and (fact['unit'].strip().lower() not in length_units())
        ):
            continue
        if field == 'quantity' and PANEL_COUNT.fullmatch(str(fact['value'])):
            fact = dict(fact, per='panel')
        elif _side_quantity(fact, field):
            fact = dict(fact, per='side')
        if field == 'edge_spacing' and not fact.get('rail'):
            fact = _member_rail(fact)
        if field in ('edge_spacing', 'spacing') and isinstance(fact['value'], str):
            clauses = [(value, bound) for name, value, bound in cued_lengths(fact['value']) if name == field]
            if len(clauses) == 1:
                value, bound = clauses[0]
                fact = dict(fact, value=value, unit='mm', bound=bound or fact.get('bound'))
        shared = _shared_fixation_fact(fact, article_ids, fixation_subjects)
        if shared is not None:
            shared_fixations.append(shared)
            if field == 'quantity':
                continue
        if field == 'spacing' and fact.get('datum'):
            value = _mm(fact['value'], fact.get('unit'))
            if value is not None and not isinstance(value, list):  # a symbol is defined as one number
                definitions[_page(fact), fact['datum']].append((value, _bound(fact), fact.get('condition')))
        if is_offset_fact(fact):
            offset_facts[subject].append(fact)
        if (
            subject
            and field in FIELDS | {'spacing_span'}
            and (fact.get('rail') or fact.get('condition') or (field == 'quantity' and fact.get('per') == 'side'))
        ):
            by_occurrence[subject].append(fact)
    return by_occurrence, offset_facts, definitions, shared_fixations

def _grouped_facts(occurrence_ids, by_occurrence, offset_facts):
    """An article's facts grouped by (detail, rail, condition): each detail has its own values. A fact for all
    rails (or a per-side quantity without a rail) joins every rail group of its detail and condition, or a
    group of its own when there is none. Returns (groups, conditions)."""
    groups, conditions = defaultdict(list), {}
    offsets = defaultdict(list)
    shared_facts = []
    for subject in occurrence_ids:
        for fact in offset_facts[subject]:
            offsets[_page(fact), _condition(_rail(fact['rail']))].append(fact)
    for subject in occurrence_ids:
        for fact in by_occurrence[subject]:
            rail = _rail(fact.get('rail'))
            label = _group_condition(fact)
            condition = _condition(label)
            conditions.setdefault(condition, label)
            field = field_name(fact['property'])
            if rail == 'all_rails' or (rail is None and field == 'quantity' and fact.get('per') == 'side'):
                shared_facts.append((condition, fact, occurrence_ids.get(subject)))
                continue
            if rail is not None and field == 'edge_spacing':
                fact = _linked_edge_offset(fact, offsets[_page(fact), _condition(rail)])
            rail_key = _condition(rail)
            groups[occurrence_ids.get(subject), rail_key, condition].append(fact)
    for condition, fact, detail in shared_facts:
        matches = [
            (rail_key, items)
            for (group_detail, rail_key, key), items in groups.items()
            if rail_key is not None and group_detail == detail and (condition is None or condition == key)
        ]
        if matches:
            for rail_key, items in matches:
                attached = (
                    _linked_edge_offset(fact, offsets[_page(fact), rail_key])
                    if field_name(fact['property']) == 'edge_spacing'
                    else fact
                )
                items.append(attached)
        else:
            groups[detail, None, condition].append(fact)
    return groups, conditions

def _row_values(row):
    """(field, rail end, value as printed) of a row's installation values: spacing, quantity, each E/C end."""
    yield 'spacing', None, (row['spacing'], row['spacing_bound'], row['spacing_rule'])
    yield 'quantity', None, (row['quantity'], row['quantity_bound'], row['quantity_per'], row['quantity_rule'])
    rules = row.get('edge_spacing_rule') or {}
    for end in ('x0', 'x1'):
        yield 'edge_spacing', end, ((row.get('edge_spacing') or {}).get(end), rules.get(end))

def _hide(row, field, end):
    if field == 'edge_spacing':
        row['edge_spacing'] = dict(row['edge_spacing'] or {}, **{end: None})
        if row.get('edge_spacing_rule'):
            row['edge_spacing_rule'] = dict(row['edge_spacing_rule'], **{end: None})
        return
    for key in (field, f'{field}_bound', f'{field}_per', f'{field}_rule'):
        if key in row:
            row[key] = None

def _source_order(article, rows):
    """Rule 2.1 for the values the rows place (one row per detail, rail and condition): at one rail and
    condition, a lower source printing another value is not published (the higher one is); the same source level
    printing different values on two pages publishes none of them; values of one page are all kept (7.2). The
    questions are deliverables.build's, which compares the same readings."""
    details = {o.get('detail_id'): o for o in article.get('occurrences') or []}
    places = defaultdict(list)
    for row in rows:
        occurrence = details.get(row['detail_id']) or {}
        level = output_level(dict(view_type=occurrence.get('view_type'), page=occurrence.get('page')))
        for field, end, value in _row_values(row):
            if any(v is not None for v in value):
                key = json.dumps(value, sort_keys=True, default=str)
                places[field, end, row['rail'], _condition(row['condition'])].append(
                    (row, level, occurrence.get('page'), key)
                )
    for (field, end, *_), entries in places.items():
        best = min(level for _, level, _, _ in entries)
        top = {key for _, level, _, key in entries if level == best}
        by_page = defaultdict(set)
        for _, level, page, key in entries:
            if level == best:
                by_page[page].add(key)
        tied = len(set(map(frozenset, by_page.values()))) > 1
        for row, level, _, key in entries:
            if tied or (level > best and key not in top):  # a tie of the best level: no source settles it
                _hide(row, field, end)

def _article_rows(article, groups, conditions, reference_links, definitions, rails, records):
    """The rows of one article, one per rail and condition, added to records. A quantity is only what is
    printed (a count or a printed rule): no count is computed from spacing, sides or hosts."""
    rows = []
    for (detail, rail_key, condition), facts in (groups or {(None, None, None): []}).items():
        rail = next((_rail(fact['rail']) for fact in facts if fact.get('rail')), None) if rail_key else None
        row = _record(article, rail, conditions.get(condition), facts)
        row['detail_id'] = detail
        _resolve_spacing(row, facts, reference_links, definitions)
        if rail is not None:
            for page in {_page(f) for f in facts if _rail(f.get('rail')) == rail and _page(f) is not None}:
                rails.setdefault((page, condition, rail), row['condition'])
        records.append(row)
        rows.append(row)
    _source_order(article, rows)

def build_article_table(article_db: dict, measurements: list[dict], reference_links=(), transcription=()) -> dict:
    """Project numbered articles by rail and condition without file I/O."""
    by_occurrence, offset_facts, definitions, shared_fixations = _measurement_facts(article_db, measurements)
    rails = {}
    records = []
    for article in article_db['articles']:
        if not article['profile_id']:
            continue
        occurrence_ids = {o.get('occurrence_id'): o.get('detail_id') for o in article.get('occurrences', [])}
        groups, conditions = _grouped_facts(occurrence_ids, by_occurrence, offset_facts)
        _article_rows(article, groups, conditions, reference_links, definitions, rails, records)
    records.extend(_fixation_rows(shared_fixations, rails))
    records.sort(
        key=lambda r: (
            r['profile_id'] is None,
            r['profile_id'] or '',
            r['rail'] is None,
            r['rail'] or '',
            r['condition'] is None,
            _condition(r['condition']) or '',
        )
    )
    records.extend(_printed_rows(article_db, records))
    return dict(
        catalogue=article_db['catalogue'],
        articles=records,
        symbol_definitions=symbol_definitions(records, reference_links, transcription),
    )

def _printed_rows(article_db, records):
    """A row for each value the rail rows do not carry - printed with no rail, or with a rail scope no rail row
    takes ('each side') - under its printed condition, after the article's rail rows: the table carries every
    value, so the deliverables are only its rows. 'printed' holds the values in their published form."""
    rows = defaultdict(list)
    for row in records:
        rows[row['profile_id'] or row['profile_role']].append(row)
    printed = []
    for article in article_db['articles']:
        if not article['profile_id']:
            continue
        placements = [p for p in (placement(row) for row in rows[article['profile_id']]) if p]
        for condition, values in printed_values(article, placements).items():
            printed.append(
                dict(
                    profile_id=article['profile_id'],
                    profile_role=article['profile_role'],
                    detail_id=None,
                    rail=None,
                    condition=condition,
                    edge_spacing=dict(x0=None, x1=None),
                    spacing=None,
                    spacing_bound=None,
                    quantity=None,
                    quantity_bound=None,
                    quantity_per=None,
                    edge_spacing_rule=None,
                    spacing_rule=None,
                    spacing_span_rule=None,
                    quantity_rule=None,
                    conflicts=[],
                    pages=[],
                    evidence=[],
                    printed=values,
                )
            )
    return printed

def article_table_review_questions(outputs, measurements, piece_layout_pages):
    """Validate saved observations without changing their classifications."""
    rail_facts = {
        (fact.get('canonical_subject_id'), _page(fact))
        for fact in measurements
        if field_name(fact['property']) in FIELDS and _rail(fact.get('rail')) not in (None, 'all_rails')
    }
    # An article placed along a rail: it has an edge distance or a spacing on that page.
    placed = {
        (fact.get('canonical_subject_id'), _page(fact))
        for fact in measurements
        if field_name(fact['property']) in ('edge_spacing', 'spacing')
    }
    observed = defaultdict(list)

    symbolic_depths = {
        (fact.get('canonical_subject_id'), _page(fact))
        for fact in measurements
        if field_name(fact['property']) == 'depth' and nonnumeric_depth(fact)
    }
    for detail in outputs:
        for article in detail['article_database']:
            identity = article.get('profile_id') or article.get('occurrence_id') or article['label']
            observed[detail['page'], identity].append(article)
    for (page, identity), articles in observed.items():
        if any(nonnumeric_depth(a.get('depth')) or (a.get('occurrence_id'), page) in symbolic_depths for a in articles):
            yield question(
                'symbolic_depth_is_length',
                'nonnumeric depth kept as length',
                {'pdf_page': page},
                about=(articles[0].get('profile_id'), ['depth']),
                profile_id=articles[0].get('profile_id'),
            )
        if any(a.get('profile_id') and a['profile_role'] in ('glass', 'infill') for a in articles):
            yield question(
                'numbered_glass_role',
                'numbered article given glass role',
                {'pdf_page': page},
                about=(identity, ['profile_role']),
                profile_id=identity,
            )
        if (
            page in piece_layout_pages
            and any((a.get('occurrence_id'), page) in placed for a in articles)
            and not any((a.get('occurrence_id'), page) in rail_facts for a in articles)
        ):
            yield question(
                'piece_layout_missing_rail',
                'no rail recorded on piece_layout page',
                {'pdf_page': page},
                profile_id=articles[0].get('profile_id'),
                label=articles[0]['label'],
            )

def article_table_value_questions(table_data):
    for row in table_data['articles']:
        if row['profile_role'] == 'fixation_point' and row['rail'] is None:
            yield question(
                'fixation_points_missing_rail',
                'fixation-point count has no rail',
                {'pdf_page': row['pages'][0] if row['pages'] else None},
                condition=row['condition'],
                evidence=row['evidence'],
            )
