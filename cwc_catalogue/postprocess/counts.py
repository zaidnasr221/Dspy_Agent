"""Counts and rules of an article: a printed count ('2 per transom', '2-4'), a count rule ('As per grids') and a length
rule, each kept as printed and never evaluated."""

import re
from copy import deepcopy

from cwc_catalogue.knowledge.numbers import parse_length
from cwc_catalogue.knowledge.rules import knowledge
from cwc_catalogue.postprocess.lengths import LENGTH_FIELDS
from cwc_catalogue.postprocess.scope import count_range, parse_count

# 'approx 2': a count as printed (knowledge/spacing_notation.json approximate_markers)
_MARKERS = '|'.join(map(re.escape, sorted(knowledge('spacing_notation')['approximate_markers'], key=len, reverse=True)))

APPROX = re.compile(rf'(?i)\s*(?:{_MARKERS})\s*\d+(?:\.\d+)?(?:\s+.*)?')

def _is_count_text(value):
    """A count as printed: a count, or an approximate one ('approx 2')."""
    return _count(value) is not None or (isinstance(value, str) and APPROX.fullmatch(value) is not None)

def joined_counts(value):
    """Counts of one page joined 'a | b' ('2 per side | 4 per transom'): kept as printed."""
    return isinstance(value, str) and ' | ' in value and all(map(_is_count_text, value.split(' | ')))

def _is_rule(value):
    """A printed quantity rule ('As per grids'): text that is no count."""
    return isinstance(value, str) and not _is_count_text(value) and not joined_counts(value)

def _split_rules(fact):
    """A joined text of counts and rules ('2 | as per grids'): (the counts, or None; the rules, or None)."""
    parts = str(fact['value']).split(' | ')
    counts, rules = [p for p in parts if _is_count_text(p)], [p for p in parts if not _is_count_text(p)]
    return (
        dict(fact, value=' | '.join(counts)) if counts else None,
        dict(fact, value=' | '.join(rules)) if rules else None,
    )

def _normalised(field, fact):
    """A count printed as text is a number or [min, max]; a length printed as text is in mm."""
    if field == 'quantity' and isinstance(fact.get('value'), str) and (count := _count(fact['value'])):
        return dict(fact, value=count[0], bound=count[1] or fact.get('bound'), per=count[2] or fact.get('per'))
    if field in LENGTH_FIELDS and isinstance(fact.get('value'), str):
        if (parsed := parse_length(fact['value'], fact.get('unit'))) is not None:
            return dict(fact, value=parsed[0], unit='mm', bound=parsed[1] or fact.get('bound'))
    return fact

def _count(value):
    """A printed count as (value, bound, per): '2 per transom', 'min 2', a range '2-4 per side' or [2, 4] ([2, 4],
    'interval'); None when it is not a count (a rule)."""
    if isinstance(value, list) and len(value) == 2 and all(type(v) in (int, float) for v in value):
        return value, 'interval', None
    if count := parse_count(value):
        return float(count[0]), count[1], count[2]
    if found := count_range(value):
        return found[0], 'interval', found[1]
    return None

def _quantity_text(article):
    """A count printed as text ('2 per transom', '2-4') is the quantity, and counts of one page joined
    '2 per side | 4 per transom' stay as printed; a rule ('As per grids') is a rule, kept in other.quantity_rule
    wherever it is printed (a reading set aside by _merge, another place, other.quantity): the quantity stays
    null (no rule is applied) and is not asked for, the rule being what is printed."""
    rules = article.pop('quantity_rules', [])
    core = article.get('quantity')
    if core and _is_rule(core.get('value')):
        counts, rule = _split_rules(core)
        rules.append(rule)
        article['quantity'] = counts and _normalised('quantity', counts)
    elif core:
        article['quantity'] = _normalised('quantity', core)
    places = (article.get('places') or {}).get('quantity') or []
    if any(_is_rule(fact.get('value')) for fact in places):
        rules += [fact for fact in places if _is_rule(fact.get('value'))]
        article['places']['quantity'] = [fact for fact in places if not _is_rule(fact.get('value'))]
    extra = article['other'].pop('quantity', None)
    count = extra and _count(extra.get('value'))
    if count and article.get('quantity') is None:
        article['quantity'] = dict(
            extra,
            value=count[0],
            bound=count[1] or extra.get('bound'),
            per=count[2] or extra.get('per'),
            per_article=None,
            per_occurrence_id=None,
        )
    elif extra and not count and not joined_counts(extra.get('value')):
        rules.append(extra)
    if rules:
        once = {}
        for rule in rules:  # each rule once, whatever its letter case
            once.setdefault(' '.join(str(rule['value']).casefold().split()), rule)
        texts = list(once.values())
        kept = {k: v for k, v in texts[0].items() if k not in ('per', 'per_article', 'per_occurrence_id')}
        article['other'].setdefault(
            'quantity_rule',
            dict(
                kept,
                value=' | '.join(str(r['value']) for r in texts),
                evidence=[e for r in texts for e in r.get('evidence') or []],
            ),
        )
    if article.get('quantity') is not None or article['other'].get('quantity_rule'):
        article['missing_information'] = [m for m in article['missing_information'] if m != 'quantity']

def _length_rule(article):
    """Cutting formulas and printed length rules become one verbatim, unevaluated length_rule."""
    other = article['other']
    candidates = []
    for name in ('cutting_formula', 'length'):
        fact = other.get(name)
        if not fact or not isinstance(fact.get('value'), str) or parse_length(fact['value'], fact.get('unit')):
            continue
        first, _, rest = fact['value'].partition('\n')
        candidates.append(
            (name, dict(fact, value=first.strip(), condition=fact.get('condition') or rest.strip() or None))
        )
    if not candidates:
        return
    rule, moved = deepcopy(candidates[0][1]), set()
    for name, fact in candidates:
        if fact['value'] == rule['value']:
            rule['evidence'] += [e for e in fact.get('evidence', []) if e not in rule['evidence']]
            del other[name]
            moved.add(name)  # its questions are the length_rule's; a name left in other keeps its own
    other['length_rule'] = rule
    article['conflicts'] = [dict(c, field='length_rule') if c['field'] in moved else c for c in article['conflicts']]
