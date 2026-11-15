"""Build the flat article projection from saved facts."""
from ast import literal_eval
from collections import defaultdict
import json
import re

from facade_dspy.catalogue.articles import _field_name
from facade_dspy.knowledge.rules import knowledge


NOTATION = knowledge('spacing_notation')
ALIASES = {alias: rail for rail, aliases in NOTATION['rail_aliases'].items() for alias in aliases}
FIELDS = {'depth', 'edge_spacing', 'spacing', 'quantity'}
TEXT_FIELDS = ('material', 'finish', 'color')
CONFLICT_VALUE = re.compile(r'^(\{.*\}) on page (\d+)$')
BOUNDS = {'minimum': 'min', 'maximum': 'max', 'exact': 'exact'}
MM = {'': 1, 'mm': 1, 'cm': 10, 'm': 1000}
MEASURE = re.compile(r'\s*([+-]?\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\s*', re.I)
COUNT = re.compile(r'\s*(?:x\s*(\d+)|(\d+)\s*(?:pcs|no\.))\s*', re.I)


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
    match = MEASURE.fullmatch(str(value))
    if not match:
        return None
    factor = MM.get((unit or match[2] or '').lower())
    return float(match[1].replace(',', '.')) * factor if factor else None


def _bound(fact):
    return BOUNDS.get(fact.get('bound') or 'exact')


def _pick(row, name, candidates):
    if not candidates:
        return None
    first, fact = candidates[0]
    for other, source in candidates[1:]:
        if first != other:
            row['conflicts'].append(name + ': ' + (
                f'{first:g} (p{_page(fact)}) vs {other:g} (p{_page(source)})'
                if isinstance(first, (int, float)) and isinstance(other, (int, float))
                else f'{first} (p{_page(fact)}) vs {other} (p{_page(source)})'
            ))
            return None
    return first


def _edges(row, facts):
    slots = defaultdict(list)
    expressions = defaultdict(list)
    unknown_end = None
    for fact in facts:
        reference = fact.get('edge_reference') or {}
        end = reference.get('rail_end')
        value = fact['value']
        quote = fact.get('source_text') or fact.get('evidence_text') or ''
        if not isinstance(quote, str):
            quote = ''
        if not end and not re.search(r'\b(?:both|each) ends?\b', quote, re.I):
            unknown_end = str(value)
            continue
        ends = [end] if end else ['x0', 'x1']
        bound = _bound(fact)
        limits = [('min', value[0]), ('max', value[1])] if (
            fact.get('bound') == 'interval' and isinstance(value, list) and len(value) == 2
        ) else [(b, value) for b in (('min', 'max') if bound == 'exact' else (bound,)) if b]
        offset = reference.get('offset') if reference.get('measured_from') == 'dimension_line' else None
        for end in ends:
            prefix = 'edge_spacing_' + end
            for limit, printed in limits:
                number = _mm(printed, fact.get('unit'))
                name = prefix + '_' + limit
                if number is None:
                    expressions[name].append((str(printed) + (f' + {offset:g}' if offset is not None else ''), fact))
                    continue
                slots[name].append((number + (_mm(offset, reference.get('offset_unit')) or 0), fact))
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
    if unknown_end is not None:
        row['edge_spacing_rule'] = {'unknown_end': unknown_end}
    elif any(rule is not None for rule in rules.values()):
        row['edge_spacing_rule'] = rules


def _quantity(fact):
    value = fact['value']
    if isinstance(value, (float, int)) and int(value) == value:
        return int(value)
    match = COUNT.fullmatch(str(value))
    if match:
        return int(match[1] or match[2])
    if str(value).strip().isdigit():
        return int(value)
    return None


def _article_conflicts(article):
    """Project the catalogue's formatted and legacy conflict records."""
    by_field = defaultdict(list)
    for conflict in article.get('conflicts', []):
        field, _, detail = conflict.partition(': ')
        if field in FIELDS or field in TEXT_FIELDS:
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
                page = int(match[2])
                if alternative != value:
                    formatted.setdefault(str(alternative), []).append(page)
                else:
                    same_value.append((match[1], page))
            elif ' vs ' in detail:
                yield field, original
            else:
                try:
                    alternative, _ = literal_eval(detail)
                except (ValueError, SyntaxError, TypeError):
                    yield field, original
                else:
                    if alternative != value:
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


def _hide_conflicted_values(row, article):
    for field, conflict in _article_conflicts(article):
        if conflict not in row['conflicts']:
            row['conflicts'].append(conflict)
        row[field] = None
        for sibling in ('rule', 'bound', 'per', 'source'):
            key = f'{field}_{sibling}'
            if key in row:
                row[key] = None


def _record(article, rail, condition, facts, fallback):
    piece = article['article_type'] == 'piece'
    row = dict(profile_id=article['profile_id'], profile_role=article['profile_role'],
               article_type=article['article_type'], rail=rail, condition=condition,
               depth=None, edge_spacing=dict(x0=None, x1=None) if piece else None,
               spacing=None, spacing_bound=None, quantity=None, quantity_bound=None,
               quantity_per=None, quantity_source=None, material=None, finish=None,
               color=None, edge_spacing_rule=None, spacing_rule=None, quantity_rule=None,
               conflicts=[], pages=[])
    by_field = defaultdict(list)
    for fact in facts:
        by_field[_field_name(fact['property'])].append(fact)
    if fallback:
        for field in FIELDS - {'depth'}:
            if article.get(field):
                by_field[field].append(article[field])
    if not by_field['depth'] and article.get('depth'):
        by_field['depth'].append(article['depth'])
    pages = {item['page'] for item in article.get('occurrences', []) if item.get('page') is not None}
    for field in TEXT_FIELDS:
        fact = article.get(field)
        if fact and fact['value'] is not None:
            row[field] = str(fact['value'])
            pages.update(_pages(fact))
    for field, values in by_field.items():
        if piece or field not in ('edge_spacing', 'spacing'):
            for fact in values:
                pages.update(_pages(fact))
    row['pages'] = sorted(pages)
    row['depth'] = _pick(row, 'depth', [(_mm(f['value'], f.get('unit')), f) for f in by_field['depth'] if _bound(f) == 'exact'])
    if piece:
        _edges(row, by_field['edge_spacing'])
        spacing = _pick(row, 'spacing', [((_mm(f['value'], f.get('unit')), _bound(f), str(f['value']) if _mm(f['value'], f.get('unit')) is None else None), f) for f in by_field['spacing']])
        if spacing is not None:
            row['spacing'], bound, rule = spacing
            if rule is None:
                row['spacing_bound'] = bound
            else:
                row['spacing_rule'] = rule
    quantity = _pick(row, 'quantity', [((_quantity(f), _bound(f), f.get('per'), str(f['value']) if _quantity(f) is None else None), f) for f in by_field['quantity']])
    if quantity is not None:
        row['quantity'], row['quantity_bound'], row['quantity_per'], rule = quantity
        row['quantity_source'] = 'explicit' if rule is None else 'rule'
        if rule is not None:
            row['quantity_bound'] = None
            row['quantity_rule'] = rule
    _hide_conflicted_values(row, article)
    return row


def _panel(article, condition, sides):
    if set(sides) != set(NOTATION['panel_sides']):
        return None
    quantities = [sides[side]['quantity'] for side in NOTATION['panel_sides']]
    row = _record(article, None, condition, [], False)
    row.update(quantity=sum(quantities), quantity_source='derived', quantity_per='panel',
               quantity_bound='min' if any(x['quantity_bound'] == 'min' for x in sides.values()) else 'exact')
    row['quantity_rule'] = (f'{quantities[0]} per side × {len(quantities)} sides'
                                if len(set(quantities)) == 1 else ' + '.join(map(str, quantities)))
    row['pages'] = sorted(set(row['pages']).union(*(side['pages'] for side in sides.values())))
    return row


def _condition(text):
    return ' '.join(text.lower().split()) if text else None


def _multiply(row, fact, host):
    count = _quantity(fact)
    if count is None:
        return
    row.update(quantity=count * host['quantity'], quantity_source='derived',
               quantity_per=host['quantity_per'],
               quantity_bound='min' if 'min' in (_bound(fact), host['quantity_bound']) else _bound(fact))
    row['quantity_rule'] = f"{count} per {fact['per']} × {host['quantity']}"
    row['pages'] = sorted(set(row['pages']) | set(host['pages']) | _pages(fact))


def _resolve_spacing(row, facts, links, definitions):
    symbol = row['spacing_rule']
    if symbol is None:
        return
    pages = {_page(fact) for fact in facts
             if _field_name(fact['property']) == 'spacing' and fact['value'] == symbol}
    pattern = re.compile(r'(?<![\w./])' + re.escape(symbol) + r'(?![\w./])')
    targets = {page for link in links
               if link['from_page'] in pages and link.get('status') == 'resolved'
               and pattern.search(link.get('definition_note', ''))
               for page in link['target_pages']}
    if len(targets) != 1:
        return
    page = next(iter(targets))
    options = definitions.get((page, symbol), [])
    matching = {(value, bound) for value, bound, condition in options
                if _condition(condition) == _condition(row['condition'])}
    if len(matching) == 1:
        row['spacing'], row['spacing_bound'] = next(iter(matching))
        row['spacing_rule'] = f'{symbol} (p{page})'
        row['pages'] = sorted(set(row['pages']) | {page})
    elif len(options) > 1:
        conditions = sorted({condition for _, _, condition in options if condition})
        if conditions:
            row['spacing_rule'] = f"{symbol}: see p{page} (depends on {' / '.join(conditions)})"
            row['pages'] = sorted(set(row['pages']) | {page})


def build_flat(article_db: dict, measurements: list[dict], reference_links=()) -> dict:
    """Project numbered articles by rail and condition without file I/O."""
    by_occurrence = defaultdict(list)
    definitions = defaultdict(list)
    for fact in measurements:
        subject = fact.get('canonical_subject_id')
        field = _field_name(fact['property'])
        if field == 'spacing' and fact.get('datum'):
            value = _mm(fact['value'], fact.get('unit'))
            if value is not None:
                definitions[_page(fact), fact['datum']].append((value, _bound(fact), fact.get('condition')))
        if subject and field in FIELDS and (fact.get('rail') or fact.get('condition')):
            by_occurrence[subject].append(fact)
    records = []
    hosts = defaultdict(list)
    multipliers = []
    for article in article_db['articles']:
        if not article['profile_id']:
            continue
        groups, conditions, panels = defaultdict(list), {}, defaultdict(dict)
        occurrence_ids = {o.get('occurrence_id'): o.get('detail_id') for o in article.get('occurrences', [])}
        for subject in occurrence_ids:
            for fact in by_occurrence[subject]:
                rail = ' '.join((fact.get('rail') or '').lower().split()) or None
                condition = _condition(fact.get('condition'))
                conditions.setdefault(condition, fact.get('condition'))
                groups[ALIASES.get(rail, rail), condition].append(fact)
        for (rail, condition), facts in (groups or {(None, None): []}).items():
            row = _record(article, rail, conditions.get(condition), facts, not groups)
            _resolve_spacing(row, facts, reference_links, definitions)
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
                if (rail in NOTATION['panel_sides'] and row['quantity_per'] == 'side'
                        and row['quantity_source'] == 'explicit' and occurrence_ids[subject] is not None):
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
    for row, fact, host, condition in multipliers:
        candidates = {id(r): r for r in hosts[host, condition] if r is not row}
        if len(candidates) == 1:
            _multiply(row, fact, next(iter(candidates.values())))
    records.sort(key=lambda r: (r['profile_id'], r['rail'] is None, r['rail'] or '',
                                r['condition'] is None, _condition(r['condition']) or ''))
    return dict(catalogue=article_db['catalogue'], articles=records)
