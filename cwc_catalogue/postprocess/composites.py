"""What articles are made of or used with, across the catalogue: composite articles, the infill a pair is used for, and
two spellings of one article number."""

import re
from collections import defaultdict

from cwc_catalogue.knowledge.numbers import NUMBER, parse_length, printed_number
from cwc_catalogue.postprocess.articles import field_name
from cwc_catalogue.postprocess.conflicts import find_conflict
from cwc_catalogue.postprocess.lengths import length_key
from cwc_catalogue.postprocess.merge import _resolve
from cwc_catalogue.postprocess.names import INFILL_NAMES, infill_name
from cwc_catalogue.postprocess.scope import component_names
from cwc_catalogue.postprocess.sizes import SAME_SIZE
from cwc_catalogue.postprocess.source_order import DRAWING

def _compact_ids(outputs):
    """'VE 116' is the article 'VE116' when the joined form is printed elsewhere in the document; a space between
    two digits ('100 200-4.5') is never part of an article number (review 2026-12-16): '100200-4.5'."""
    ids = {row['profile_id'] for output in outputs for row in output['article_database'] if row['profile_id']}
    joined = {re.sub(r'\s+', '', i): i for i in ids if not re.search(r'\s', i)}
    aliases = {}
    for i in (i for i in ids if re.search(r'\s', i)):
        if (whole := re.sub(r'\s+', '', i)) in joined:
            aliases[i] = joined[whole]
        elif (digits := re.sub(r'(?<=\d)\s+(?=\d)', '', i)) != i:
            aliases[i] = digits
    return aliases

INFILL_WORDS = re.compile(
    r'(?<![^\W\d_])(?:%s)(?![^\W\d_])' % '|'.join(n.replace('_', r'[\s_]+') for n in INFILL_NAMES), re.I
)

def _infills_used_with(articles, assemblies):
    """Parts used together for an infill ('used_with', condition '4 mm infill', 'infill 9 (44.2)'): that infill is
    an infill_constraint of each numbered part (ADR 5.4.11), kept in other.infill_used_with, every infill once
    (review 2026-12-16)."""
    by_id = {a['profile_id']: a for a in articles if a.get('profile_id')}
    for item in assemblies:
        if item['relation'] != 'used_with':
            continue
        for condition in item.get('conditions') or []:
            if not isinstance(condition, str) or not INFILL_WORDS.search(condition) or not re.search(r'\d', condition):
                continue
            infill = ' '.join(INFILL_WORDS.sub(' ', condition).split()).strip(' :,;-')
            for participant in item['participants']:
                article = by_id.get(participant['article'])
                if article is None or not infill:
                    continue
                fact = article['other'].get('infill_used_with')
                if not isinstance(fact, dict):  # a value read under that name is kept as the first infill
                    fact = dict(value='' if fact is None else fact, unit=None, evidence=[])
                    article['other']['infill_used_with'] = fact
                previous = '' if fact.get('value') is None else str(fact['value'])
                values = [v for v in previous.split(' | ') if v]
                if infill not in values:
                    fact['value'] = ' | '.join([*values, infill])
                source = dict(page=item['page'], kind='table', bbox=None, text=condition)
                evidence = fact.setdefault('evidence', [])
                if source not in evidence:
                    evidence.append(source)

def _infill_limits(value, unit):
    """[(min, max)] of an infill as printed, in mm: each value of 'a | b', a range, one limit ('<= 44'), or the number
    a text gives first ('9 (44.2)'); a value with no number has none."""
    if isinstance(value, list):
        low, high = (None if v is None else float(v) for v in value)
        return [(float('-inf') if low is None else low, float('inf') if high is None else high)]
    limits = []
    for text in str(value).split(' | '):
        if keys := length_key(text, unit):
            low, high = keys[0][0], keys[0][-1]
            bound = (parse_length(text, unit) or (None, None))[1]
            limits.append((float('-inf') if bound == 'maximum' else low, float('inf') if bound == 'minimum' else high))
        elif first := re.search(NUMBER, text):
            limits.append((float(printed_number(first[0])),) * 2)
    return limits

def _confirm_infills(article, drawn):
    """The glass thicknesses drawings print for the part (drawn: (name, fact, page)), looked up in the infills the
    tables give it (decided 2026-12-23): one in their list, or in one of its ranges, is that infill; another one is a
    question, and the tables' list stays. The infill of a part no table lists is the drawing's."""
    listed = {name: fact for name, fact in article['other'].items() if infill_name(name, fact)}
    if not listed:
        for name in dict.fromkeys(name for name, _, _ in drawn):
            facts = [(fact, page, DRAWING, False) for n, fact, page in drawn if n == name]
            article['other'][name] = _resolve(name, facts, keep_all=True)[0]
        return
    known = [limits for fact in listed.values() for limits in _infill_limits(fact.get('value'), fact.get('unit'))]

    def found(fact):  # each printed value stands in the list, or is a range holding a value of it
        return all(
            any(
                low - SAME_SIZE <= a and b <= high + SAME_SIZE or a - SAME_SIZE <= low and high <= b + SAME_SIZE
                for low, high in known
            )
            for a, b in _infill_limits(fact.get('value'), fact.get('unit'))
        )

    if others := [(fact, page) for _, fact, page in drawn if not found(fact)]:
        article['conflicts'].append(
            find_conflict('infill_constraint', [*((f, None) for f in listed.values()), *others])
        )

def _composed(outputs, aliases, numbered):
    """{id(output): 'composed' relations}: a composite article read with the articles it is made of
    (scope_rules.json component_names: 'K10' read with 'profile: A1 | A2'), two or more, each printed as an article
    of the catalogue (review 2026-12-16). One relation per composite article, in the first detail that reads it."""
    found = {}  # composite article -> (its first output, its row there, its parts, evidence)
    for output in outputs:
        for row in output['article_database']:
            whole = aliases.get(row['profile_id'], row['profile_id'])
            if whole not in numbered:
                continue
            for name, fact in (row.get('other') or {}).items():
                if field_name(name) not in component_names() or not isinstance((fact or {}).get('value'), str):
                    continue
                parts = [p.strip() for p in re.split(r'\s*(?:[|,;+&/]|\band\b)\s*', fact['value']) if p.strip()]
                parts = [aliases.get(p, p) for p in parts]
                if not parts or any(p not in numbered or p == whole for p in parts):
                    continue
                first = found.setdefault(whole, (output, row, [], []))
                first[2].extend(p for p in parts if p not in first[2])
                evidence = fact.get('evidence') or [dict(page=output['page'], kind='table', bbox=None, text=None)]
                first[3].extend(e for e in evidence if e not in first[3])
    relations = defaultdict(list)
    for whole, (output, row, parts, evidence) in found.items():
        if len(parts) < 2:  # made of two articles or more: one partner printed beside it is what it is used with
            continue
        relations[id(output)].append(
            dict(
                assembly_id=f"composed:{output['detail_id']}:{whole}",
                detail_id=output['detail_id'],
                page=output['page'],
                view_type=output.get('view_type'),
                relation='composed',
                participants=[
                    dict(article=whole, role='composite', occurrence_id=row.get('occurrence_id'), name=None),
                    *(dict(article=p, role='component', occurrence_id=None, name=None) for p in parts),
                ],
                evidence=evidence,
                evidence_status='explicit',
            )
        )
    return relations
