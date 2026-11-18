"""Build the article table from saved facts."""

from ast import literal_eval
from collections import defaultdict
import json
import re

from facade_dspy.catalogue.articles import _field_name
from facade_dspy.catalogue.conflicts import claim_conflict, consolidate_conflicts, is_ditto
from facade_dspy.catalogue.lengths import is_repeat_span
from facade_dspy.knowledge.rules import classes, knowledge
from facade_dspy.catalogue.edge_spacing import edge_ends, edge_limits, edge_to_centre
from facade_dspy.knowledge.numbers import count_token, cued_lengths, length_units, parse_length, printed_count


NOTATION = knowledge('spacing_notation')
ALIASES = {
    alias: rail for rail, aliases in (NOTATION['rail_aliases'] | NOTATION['member_rails']).items() for alias in aliases
}
RAIL_MATCHERS = [
    (re.compile(r'(?<!\w)' + re.escape(alias) + r'(?!\w)'), rail)
    for alias, rail in sorted(ALIASES.items(), key=lambda item: -len(item[0]))
]
MEMBER_MATCHERS = [(pattern, rail) for pattern, rail in RAIL_MATCHERS if rail in NOTATION['member_rails']]
FIELDS = {'depth', 'edge_spacing', 'spacing', 'quantity'}
TEXT_FIELDS = ('material', 'finish', 'color')
CONFLICT_VALUE = re.compile(r'^(\{.*\}) on page (\d+)$')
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


def _pick(row, name, candidates):
    if not candidates:
        return None
    first, fact = candidates[0]
    if any(value != first for value, _ in candidates[1:]):
        text = claim_conflict((dict(source, value=value), _page(source)) for value, source in candidates)
        if text:
            row['conflicts'].append(f'{name}: {text}')
            return None
    return first


def _edges(row, facts):
    slots = defaultdict(list)
    expressions = defaultdict(list)
    approximate_ends = set()
    corrected_ends = set()
    for fact in facts:
        if fact.get('_offset_conflicts'):
            for conflict in fact['_offset_conflicts']:
                if conflict not in row['conflicts']:
                    row['conflicts'].append(conflict)
            continue
        reference = fact.get('edge_reference') or {}
        value = fact['value']
        # No rail end shown: the value applies to both ends (#179).
        ends = edge_ends(reference)
        bound = _bound(fact)
        limits = (
            [('min', value[0]), ('max', value[1])]
            if (fact.get('bound') == 'interval' and isinstance(value, list) and len(value) == 2)
            else [(b, value) for b in (('min', 'max') if bound in ('exact', 'approx') else (bound,)) if b]
        )
        if bound == 'approx':
            approximate_ends.update(ends)
        offset = reference.get('offset') if reference.get('measured_from') == 'dimension_line' else None
        offset_text = (
            f' {"-" if offset < 0 else "+"} {abs(offset):g}'
            if type(offset) in (int, float)
            else ' + offset not printed'
            if reference.get('measured_from') == 'dimension_line'
            else ''
        )
        # The one edge_spacing calculation (#179); what it cannot resolve stays a printed rule. An interval's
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
                if result['abs_corrected']:
                    corrected_ends.add(end)
                slots[name].append((result['value'], fact))
    rules = {}
    for end in ('x0', 'x1'):
        names = [f'edge_spacing_{end}_{bound}' for bound in ('min', 'max')]
        limits = []
        end_rules = []
        for name in names:
            value = _pick(row, name, slots[name] + expressions[name])
            limits.append(value if isinstance(value, (float, int)) else None)
            end_rules.append(value if isinstance(value, str) else None)
        row['edge_spacing'][end] = limits if any(value is not None for value in limits) else None
        rules[end] = end_rules if any(rule is not None for rule in end_rules) else None
    if any(rule is not None for rule in rules.values()):
        row['edge_spacing_rule'] = rules
    if approximate_ends:
        row['edge_spacing_bound'] = {end: 'approx' for end in ('x0', 'x1') if end in approximate_ends}
    corrected = [end for end in ('x0', 'x1') if end in corrected_ends and row['edge_spacing'][end]]
    if corrected:
        row['edge_spacing_abs_corrected'] = corrected


def _quantity(fact):
    value = fact['value']
    if isinstance(value, (float, int)) and int(value) == value:
        return int(value)
    match = COUNT.fullmatch(str(value)) or APPROX_COUNT.fullmatch(str(value))
    if match:
        return printed_count(next(group for group in match.groups() if group is not None))
    return printed_count(str(value))


def _numeric_or_rule(fact, value):
    return (str(fact['value']) if value is None else value), fact


def _select_fact(row, name, candidates):
    if not candidates:
        return None
    first, fact = candidates[0]
    if any(
        (first, _bound(fact), fact.get('per')) != (other, _bound(source), source.get('per'))
        for other, source in candidates[1:]
    ):
        text = claim_conflict((dict(source, value=value), _page(source)) for value, source in candidates)
        if text:
            row['conflicts'].append(f'{name}: {text}')
            return None
    return first, fact


def _article_conflicts(article):
    """Project the catalogue's formatted and legacy conflict records."""
    by_field = defaultdict(list)
    for conflict in article.get('conflicts', []):
        field, _, detail = conflict.partition(': ')
        if field in FIELDS or field in TEXT_FIELDS or field == 'constraint':
            by_field[field].append((conflict, detail))

    for field, conflicts in by_field.items():
        selected = article.get(field) or {}
        value = selected.get('value')
        pages = sorted(_pages(selected))
        formatted = {}
        legacy = []
        same_value = []
        for original, detail in conflicts:
            match = CONFLICT_VALUE.fullmatch(detail)
            if match:
                alternative = json.loads(match[1])['value']
                if field == 'spacing' and is_repeat_span(alternative):
                    continue
                page = int(match[2])
                if alternative != value:
                    formatted.setdefault(str(alternative), []).append(page)
                else:
                    same_value.append((match[1], page))
            elif ' vs ' in detail or ' | ' in detail:
                claims = [
                    part
                    for part in re.split(r' \| | vs ', detail)
                    if field != 'spacing' or not is_repeat_span(re.sub(r' \(p[^)]*\)$', '', part))
                ]
                for line in consolidate_conflicts([f"{field}: {' | '.join(claims)}"]):
                    yield field, line
            else:
                try:
                    alternative, _ = literal_eval(detail)
                except (ValueError, SyntaxError, TypeError):
                    yield field, original
                else:
                    if alternative != value and not (field == 'spacing' and is_repeat_span(alternative)):
                        legacy.append(str(alternative))
        selected_pages = sorted({page for _, page in same_value})
        left_page = pages[0] if pages else '?'
        for alternative, locations in formatted.items():
            for page in sorted(set(locations)):
                primary_page = next((p for p in selected_pages if p != page), left_page)
                yield field, f'{field}: {value} (p{primary_page}) vs {alternative} (p{page})'
        for alternative in dict.fromkeys(legacy):
            if alternative not in formatted:
                yield field, f'{field}: {value} (p{left_page}) vs {alternative} (p?)'
        if not formatted and not legacy:
            # Equal values can still conflict on a bound or another qualifier.
            for alternative, page in same_value:
                yield field, f'{field}: {value} (p{left_page}) vs {alternative} (p{page})'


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


def _constraint(article):
    value = (article.get('constraint') or {}).get('value')
    if isinstance(value, list) and len(value) == 2:
        return tuple(value)
    return value if isinstance(value, (int, float)) else None


def _record(article, rail, condition, facts, fallback):
    piece = article['article_type'] == 'piece'
    row = dict(
        profile_id=article['profile_id'],
        profile_role=article['profile_role'],
        article_type=article['article_type'],
        rail=rail,
        condition=condition,
        depth=None,
        constraint=_constraint(article),
        edge_spacing=dict(x0=None, x1=None) if piece else None,
        spacing=None,
        spacing_bound=None,
        quantity=None,
        quantity_bound=None,
        quantity_per=None,
        quantity_source=None,
        material=None,
        finish=None,
        color=None,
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
        by_field[_field_name(fact['property'])].append(fact)
    own_fields = {field for field in ('edge_spacing', 'spacing', 'quantity') if by_field[field]}
    if fallback:
        for field in FIELDS - {'depth'}:
            if article.get(field):
                by_field[field].append(article[field])
    if not by_field['depth'] and article.get('depth'):
        by_field['depth'].append(article['depth'])
    pages = {item['page'] for item in article.get('occurrences', []) if item.get('page') is not None}
    for field in TEXT_FIELDS:
        fact = article.get(field)
        if fact and fact['value'] is not None and not is_ditto(fact['value']):
            row[field] = str(fact['value'])
            pages.update(_pages(fact))
    for field, values in by_field.items():
        if piece or field not in ('edge_spacing', 'spacing'):
            for fact in values:
                pages.update(_pages(fact))
                pages.update(fact.get('_offset_pages', ()))
    row['pages'] = sorted(pages)
    # A parameter has no depth of its own: its printed size is the article's constraint (article_db).
    depths = [
        (_mm(f['value'], f.get('unit')), f)
        for f in by_field['depth']
        if article['article_type'] != 'parameter'
        and _bound(f) in ('exact', 'approx')
        and parse_length(f['value'], f.get('unit')) is not None
    ]
    row['depth'] = _pick(row, 'depth', depths)
    if row['depth'] is not None and any(_bound(f) == 'approx' for _, f in depths):
        row['depth_bound'] = 'approx'
    if piece:
        _edges(row, by_field['edge_spacing'])
        spans = [f for f in by_field['spacing'] if is_repeat_span(f['value'])]
        spans.extend(by_field['spacing_span'])
        row['spacing_span_rule'] = next((str(f['value']) for f in spans if f['value'] is not None), None)
        spacing = [_numeric_or_rule(f, _mm(f['value'], f.get('unit'))) for f in by_field['spacing'] if f not in spans]
        selected = _select_fact(row, 'spacing', spacing)
        if selected is not None:
            value, fact = selected
            if isinstance(value, str):
                row['spacing_rule'] = value
            else:
                row['spacing'], row['spacing_bound'] = value, _bound(fact)
    quantity = _select_fact(row, 'quantity', [_numeric_or_rule(f, _quantity(f)) for f in by_field['quantity']])
    if quantity is not None:
        value, fact = quantity
        rule = value if isinstance(value, str) else None
        row['quantity'] = None if rule is not None else value
        row['quantity_bound'], row['quantity_per'] = _bound(fact), fact.get('per')
        row['quantity_source'] = 'explicit' if rule is None else 'rule'
        if rule is not None:
            row['quantity_bound'] = None
            row['quantity_rule'] = rule
    _hide_conflicted_values(row, article, own_fields)
    row['conflicts'] = consolidate_conflicts(row['conflicts'])
    return row


def _edge_limit(row, end, index):
    numeric = (row['edge_spacing'] or {}).get(end)
    rules = (row['edge_spacing_rule'] or {}).get(end)
    value = numeric[index] if numeric else None
    if value is not None:
        return f'{value:g}'
    return rules[index] if rules else None


def _layout_quantity_rule(row):
    spacing = row['spacing_rule']
    if row['spacing'] is not None or not spacing or not row['spacing_span_rule']:
        return
    left, right = (_edge_limit(row, end, 1) for end in ('x0', 'x1'))
    if left is not None and right is not None and not row['quantity_rule']:
        left, right = (f'({limit})' if re.search(r'\s[+-]\s', limit) else limit for limit in (left, right))
        row['quantity_rule'] = f'(L - {left} - {right}) / {spacing} + 1 per rail (L = rail length; round up)'


def _shared_fixation_fact(fact, article_ids, fixation_subjects):
    quote = fact.get('evidence') or ''
    if article_ids.search(quote):
        return None
    if (
        fact.get('canonical_subject_id') in fixation_subjects
        and _field_name(fact['property']) == 'quantity'
        and _quantity(fact) is not None
    ):
        return dict(fact, per='side')
    if not PER_SIDE.search(quote):
        return None
    synonyms = classes()['fixation_point']['synonyms']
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
        row = _record(
            dict(profile_id=None, profile_role='fixation_point', article_type='piece'), rail, label, items, False
        )
        row['evidence'] = list(dict.fromkeys(f['evidence'] for f in items if f.get('evidence')))
        yield row


def _panel(article, condition, sides):
    if set(sides) != set(NOTATION['panel_sides']):
        return None
    quantities = [sides[side]['quantity'] for side in NOTATION['panel_sides']]
    row = _record(article, None, condition, [], False)
    row.update(
        quantity=sum(quantities),
        quantity_source='derived',
        quantity_per='panel',
        quantity_bound='min' if any(x['quantity_bound'] == 'min' for x in sides.values()) else 'exact',
    )
    row['quantity_rule'] = (
        f'{quantities[0]} per side × {len(quantities)} sides'
        if len(set(quantities)) == 1
        else ' + '.join(map(str, quantities))
    )
    row['pages'] = sorted(set(row['pages']).union(*(side['pages'] for side in sides.values())))
    return row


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
    if _field_name(fact['property']) == 'quantity' and fact.get('per') == 'side' and not fact.get('rail'):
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


def _is_offset_fact(fact):
    return bool(
        fact.get('canonical_subject_id')
        and _field_name(fact['property']) not in FIELDS
        and _rail(fact.get('rail'))
        and (OFFSET_PROPERTY.search(fact['property']) or OFFSET_PROPERTY.search(fact.get('evidence') or ''))
    )


def link_edge_offsets(measurements, article_of):
    """Link an offset printed on its own ("toggle offset 30") to the edge_spacing values of the same article,
    page and rail, once, before article_db and the article table are built, so both use the same offset.
    article_of: occurrence id -> article key. Returns new facts; the inputs are not changed.
    An edge value for all rails is linked by the table per rail; article_db gets offset_per_rail and leaves
    it unresolved, since one value cannot carry several rails' offsets."""
    offsets = defaultdict(list)
    for fact in measurements:
        if not is_ditto(fact.get('value')) and _is_offset_fact(fact):
            subject = fact['canonical_subject_id']
            offsets[article_of.get(subject, subject), _page(fact)].append(fact)
    linked = []
    for fact in measurements:
        subject = fact.get('canonical_subject_id')
        if subject and _field_name(fact['property']) == 'edge_spacing' and not is_ditto(fact.get('value')):
            found = offsets[article_of.get(subject, subject), _page(fact)]
            rail = _rail(fact.get('rail') or _member_rail(fact).get('rail'))
            if rail == 'all_rails':
                if found and (fact.get('edge_reference') or {}).get('offset') is None:
                    fact = dict(fact, offset_per_rail=True)
            elif rail is not None:
                fact = _linked_edge_offset(fact, [o for o in found if _condition(_rail(o['rail'])) == _condition(rail)])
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
        text = claim_conflict(
            (dict(source, value=value, unit=None), _page(source)) for value, source in options.items()
        )
        return dict(fact, _offset_conflicts=[f'edge_spacing_offset: {text}'])
    return fact


def _multiply(row, fact, host):
    count = _quantity(fact)
    if count is None:
        return
    row.update(
        quantity=count * host['quantity'],
        quantity_source='derived',
        quantity_per=host['quantity_per'],
        quantity_bound='min' if 'min' in (_bound(fact), host['quantity_bound']) else _bound(fact),
    )
    row['quantity_rule'] = f"{count} per {fact['per']} × {host['quantity']}"
    row['pages'] = sorted(set(row['pages']) | set(host['pages']) | _pages(fact))


def _resolve_spacing(row, facts, links, definitions):
    symbol = row['spacing_rule']
    if symbol is None:
        return
    pages = {_page(fact) for fact in facts if _field_name(fact['property']) == 'spacing' and fact['value'] == symbol}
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
        conditions = sorted({condition for _, _, condition in options if condition})
        if conditions:
            row['spacing_rule'] = f"{symbol}: see p{page} (depends on {' / '.join(conditions)})"
            row['pages'] = sorted(set(row['pages']) | {page})


SYMBOL = re.compile(r'^[A-Za-z]$')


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
        field = _field_name(fact['property'])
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
            if value is not None:
                definitions[_page(fact), fact['datum']].append((value, _bound(fact), fact.get('condition')))
        if _is_offset_fact(fact):
            offset_facts[subject].append(fact)
        if (
            subject
            and field in FIELDS | {'spacing_span'}
            and (fact.get('rail') or fact.get('condition') or (field == 'quantity' and fact.get('per') == 'side'))
        ):
            by_occurrence[subject].append(fact)
    return by_occurrence, offset_facts, definitions, shared_fixations


def _grouped_facts(occurrence_ids, by_occurrence, offset_facts):
    """An article's facts grouped by (rail, condition). A fact for all rails (or a per-side quantity without
    a rail) joins every rail group of its page and condition, or a group of its own when there is none.
    Returns (groups, conditions)."""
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
            field = _field_name(fact['property'])
            if rail == 'all_rails' or (rail is None and field == 'quantity' and fact.get('per') == 'side'):
                shared_facts.append((condition, fact))
                continue
            if rail is not None and field == 'edge_spacing':
                fact = _linked_edge_offset(fact, offsets[_page(fact), _condition(rail)])
            rail_key = _condition(rail)
            groups[rail_key, condition].append(fact)
    for condition, fact in shared_facts:
        matches = [
            (rail_key, items)
            for (rail_key, key), items in groups.items()
            if rail_key is not None
            and (condition is None or condition == key)
            and any(_page(item) == _page(fact) for item in items)
        ]
        if matches:
            for rail_key, items in matches:
                attached = (
                    _linked_edge_offset(fact, offsets[_page(fact), rail_key])
                    if _field_name(fact['property']) == 'edge_spacing'
                    else fact
                )
                items.append(attached)
        else:
            groups[None, condition].append(fact)
    return groups, conditions


def _article_rows(
    article, occurrence_ids, groups, conditions, reference_links, definitions, rails, records, hosts, multipliers
):
    """The rows of one article (one per rail and condition, plus panel rows), added to records; hosts and
    multipliers collect what the per-host quantities need afterwards."""
    panels = defaultdict(dict)
    for (rail_key, condition), facts in (groups or {(None, None): []}).items():
        rail = next((_rail(fact['rail']) for fact in facts if fact.get('rail')), None) if rail_key else None
        row = _record(article, rail, conditions.get(condition), facts, not groups)
        _resolve_spacing(row, facts, reference_links, definitions)
        _layout_quantity_rule(row)
        if rail is not None:
            for page in {_page(f) for f in facts if _rail(f.get('rail')) == rail and _page(f) is not None}:
                rails.setdefault((page, condition, rail), row['condition'])
        records.append(row)
        for fact in facts:
            subject = fact['canonical_subject_id']
            if row['quantity'] is not None:
                hosts[subject, condition].append(row)
            if _field_name(fact['property']) != 'quantity':
                continue
            host = fact.get('per_occurrence_id')
            if host and fact.get('per') and row['quantity_source'] == 'explicit':
                multipliers.append((row, fact, host, condition))
            if (
                rail in NOTATION['panel_sides']
                and row['quantity_per'] == 'side'
                and row['quantity_source'] == 'explicit'
                and occurrence_ids[subject] is not None
            ):
                panels[occurrence_ids[subject], condition][rail] = row
    for (_, condition), sides in panels.items():
        row = _panel(article, conditions.get(condition), sides)
        if row is not None and not any(
            r['profile_id'] == row['profile_id'] and r['rail'] is None and r['condition'] == row['condition']
            for r in records
        ):
            records.append(row)
            for subject in occurrence_ids:
                hosts[subject, condition].append(row)


def build_article_table(article_db: dict, measurements: list[dict], reference_links=(), transcription=()) -> dict:
    """Project numbered articles by rail and condition without file I/O."""
    by_occurrence, offset_facts, definitions, shared_fixations = _measurement_facts(article_db, measurements)
    rails = {}
    records = []
    hosts = defaultdict(list)
    multipliers = []
    for article in article_db['articles']:
        if not article['profile_id']:
            continue
        occurrence_ids = {o.get('occurrence_id'): o.get('detail_id') for o in article.get('occurrences', [])}
        groups, conditions = _grouped_facts(occurrence_ids, by_occurrence, offset_facts)
        _article_rows(
            article,
            occurrence_ids,
            groups,
            conditions,
            reference_links,
            definitions,
            rails,
            records,
            hosts,
            multipliers,
        )
    for row, fact, host, condition in multipliers:
        candidates = {id(r): r for r in hosts[host, condition] if r is not row}
        if len(candidates) == 1:
            _multiply(row, fact, next(iter(candidates.values())))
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
    return dict(
        catalogue=article_db['catalogue'],
        articles=records,
        symbol_definitions=symbol_definitions(records, reference_links, transcription),
    )


def article_table_review_questions(outputs, measurements, piece_layout_pages):
    """Validate saved observations without changing their classifications."""
    rail_facts = {
        (fact.get('canonical_subject_id'), _page(fact))
        for fact in measurements
        if _field_name(fact['property']) in FIELDS and _rail(fact.get('rail')) not in (None, 'all_rails')
    }
    observed = defaultdict(list)
    from facade_dspy.catalogue.deliverables import nonnumeric_depth

    symbolic_depths = {
        (fact.get('canonical_subject_id'), _page(fact))
        for fact in measurements
        if _field_name(fact['property']) == 'depth' and nonnumeric_depth(fact)
    }
    for detail in outputs:
        for article in detail['article_database']:
            identity = article.get('profile_id') or article.get('occurrence_id') or article['label']
            observed[detail['page'], identity].append(article)
    for (page, identity), articles in observed.items():
        if any(nonnumeric_depth(a.get('depth')) or (a.get('occurrence_id'), page) in symbolic_depths for a in articles):
            yield dict(
                category='symbolic_depth_is_length',
                message='nonnumeric depth kept as length',
                profile_id=articles[0].get('profile_id'),
                provenance={'pdf_page': page},
            )
        if any(a.get('profile_id') and a['profile_role'] in ('glass', 'infill') for a in articles):
            yield dict(
                category='numbered_glass_role',
                message='numbered article given glass role',
                profile_id=identity,
                provenance={'pdf_page': page},
            )
        pieces = [a for a in articles if a.get('article_type') == 'piece']
        if (
            page in piece_layout_pages
            and pieces
            and not any((a.get('occurrence_id'), page) in rail_facts for a in pieces)
        ):
            yield dict(
                category='piece_layout_missing_rail',
                message='no rail recorded on piece_layout page',
                profile_id=pieces[0].get('profile_id'),
                label=pieces[0]['label'],
                provenance={'pdf_page': page},
            )


def offset_direction_questions(measurements, labels=None):
    """The two ends of one rail print the same limit with an offset of the same size but opposite direction
    (inward at one end, outward at the other): one direction was probably misread. A question for review;
    the values stay as read, since a layout can be asymmetric. labels: occurrence id -> printed article ID."""
    labels = labels or {}
    ends = defaultdict(lambda: defaultdict(set))
    for fact in measurements:
        reference = fact.get('edge_reference') or {}
        offset, end = reference.get('offset'), reference.get('rail_end')
        rail = _condition(_rail(fact.get('rail')))
        if (
            _field_name(fact['property']) != 'edge_spacing'
            or reference.get('measured_from') != 'dimension_line'
            or type(offset) not in (int, float)
            or not offset
            or end not in ('x0', 'x1')
            or rail is None
        ):
            continue
        size = _mm(abs(offset), reference.get('offset_unit') or fact.get('unit'))
        if size is None:
            continue
        place = (fact.get('canonical_subject_id'), _page(fact), rail, fact.get('condition'))
        limit = (str(fact['value']), fact.get('unit'), fact.get('bound'))
        ends[place, limit][end].add(round(size if offset > 0 else -size, 6))
    for ((subject, page, rail, condition), (value, unit, bound)), found in ends.items():
        if any(a == -b for a in found['x0'] for b in found['x1']):
            article = labels.get(subject) or subject
            parts = (f'{article}: edge_spacing', bound, value, unit, f'on rail {rail}', condition)
            yield dict(
                category='edge_spacing_offset_direction',
                message=' '.join(part for part in parts if part)
                + ': the offset is read inward at one end and outward at the other; check its direction',
                profile_id=labels.get(subject),
                rail=rail,
                condition=condition,
                provenance={'pdf_page': page},
            )


def article_table_value_questions(table_data):
    for row in table_data['articles']:
        if row['profile_role'] == 'fixation_point' and row['rail'] is None:
            yield dict(
                category='fixation_points_missing_rail',
                message='fixation-point count has no rail',
                condition=row['condition'],
                evidence=row['evidence'],
                provenance={'pdf_page': row['pages'][0] if row['pages'] else None},
            )


def article_table_summary(table_data):
    """Render per-page tables from the same article table records delivered as JSON."""

    def cell(value):
        if value is None:
            return ''
        return str(value).replace('|', r'\|').replace('\r', ' ').replace('\n', ' ')

    pages = defaultdict(list)
    for article in table_data['articles']:
        for page in article['pages']:
            pages[page].append(article)
    lines = ['# Article table summary']
    for page, articles in sorted(pages.items()):
        lines.extend(
            [
                '',
                f'## Page {page}',
                '',
                '| profile_id | rail | condition | x0 | x1 | spacing/rule | quantity | conflicts |',
                '| --- | --- | --- | --- | --- | --- | --- | --- |',
            ]
        )
        for article in articles:
            edges = [
                ' – '.join(_edge_limit(article, end, i) or '' for i in range(2)).strip(' –') for end in ('x0', 'x1')
            ]
            spacing = ' / '.join(cell(article[key]) for key in ('spacing', 'spacing_rule') if article[key] is not None)
            values = [
                article['profile_id'],
                article['rail'],
                article['condition'],
                *edges,
                spacing,
                article['quantity'],
                '; '.join(article['conflicts']),
            ]
            lines.append('| ' + ' | '.join(map(cell, values)) + ' |')
    for item in table_data.get('symbol_definitions', []):
        lines.extend(
            [
                '',
                f"## Symbol {item['symbol']} (used on pages {', '.join(map(str, item['used_on_pages']))};"
                f" defined on pages {', '.join(map(str, item['defined_on_pages']))})",
                '',
            ]
        )
        for label in ('definition', 'formulas', 'printed_values', 'related_notes'):
            if item[label]:
                lines.append(f"- {label.replace('_', ' ')}: " + ' | '.join(cell(t) for t in item[label]))
    return '\n'.join(lines) + '\n'
