"""What articles are made of or used with, across the catalogue: composite articles, the infill a pair is used for, and
two spellings of one article number."""

import re
from collections import defaultdict

from cwc_catalogue.postprocess.articles import field_name
from cwc_catalogue.postprocess.names import INFILL_NAMES
from cwc_catalogue.postprocess.scope import component_names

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
