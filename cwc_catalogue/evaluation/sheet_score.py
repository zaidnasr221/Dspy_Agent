"""Accuracy of a run's published deliverables against an engineer's reviewed sample (issue #185).

    python -m cwc_catalogue.evaluation.sheet_score <ground_truth.json> <run folder>

The ground truth lists, for some PDF pages, each article the engineer extracted: its names and the printed
values (depth, edge_spacing, spacing, quantity, color), plus any relations. The engineer's depth is the size
printed for the article, which the run publishes as constraint, so it is scored as constraint. A field the engineer
left out is not scored. Only the run's articles seen on those pages are scored. A value matches when its
numbers agree (units, dashes and wording aside), or, for a symbol such as "d", when the text agrees; a name
matches when the engineer's words are all in the printed name. A width and a height are compared by name; a count
by all its numbers. A relation matches a published one on those pages with the same relation and the same parts
(each part by its profile_id or printed name, any order): {"relation": "fixed", "participants": ["A1", "glass"]}.
Precision = right / given by the run; recall = right / given by the engineer.
"""

import json
import re
import sys
from pathlib import Path

FIELDS = ('names', 'constraint', 'edge_spacing', 'spacing', 'quantity', 'color')

def _key(field, value):
    text = str(value).casefold().replace('–', '-').replace('×', 'x')
    text = re.sub(r'\((?:see )?p\d+\)', '', text)  # a page reference ('d (see p10)') is not the value
    numbers = tuple(float(n) for n in re.findall(r'\d+(?:\.\d+)?', text))
    if field == 'names':
        return re.sub(r'(ing|er|s)\b', '', re.sub(r'[^a-z0-9 ]', ' ', text)).split()
    if isinstance(value, dict):  # a width and a height, by name
        return tuple(sorted((name, _key(field, side)) for name, side in value.items()))
    if field == 'quantity' and numbers:
        return ('min' if 'min' in text else 'max' if 'max' in text else '', numbers)
    return tuple(sorted(numbers)) if numbers else ' '.join(text.split())

def _text(value):
    """A published value as text: [min, max] as 'min-max', [null, 300] as 'max 300', [130, null] as 'min 130'."""
    if isinstance(value, list):
        low, high = value
        if low == high:  # an E/C range of one value
            return low
        return f'max {high}' if low is None else f'min {low}' if high is None else f'{low}-{high}'
    return value

def _given(article, field):
    """What the run gives for a field: the article's own value and every placement's."""
    if field == 'names':
        return [article.get('printed_role')] if article.get('printed_role') else []
    if field == 'constraint':  # the article's size, chosen in source order; sizes of one page joined 'a | b'
        value = article.get('constraint')
        return (
            []
            if value is None
            else [v.strip() for v in value.split(' | ')]
            if isinstance(value, str)
            else [value]
            if isinstance(value, dict)
            else [_text(value)]
        )
    places = [p.get(field) for p in article.get('placements') or []]
    values = [v for value in [article.get(field), *places] for v in _parts(value)]
    return list(dict.fromkeys(_text(v) for v in values if v is not None))

def _parts(value):
    """The single values of a published value: an E/C per end (each end's range), the different values of the
    placements (a list of E/Cs, or text joined 'a | b'); a list of two limits is one range [min, max]."""
    if isinstance(value, dict):
        return [v for end in value.values() for v in _parts(end)]
    if isinstance(value, list) and not (len(value) == 2 and all(not isinstance(v, (dict, list)) for v in value)):
        return [v for item in value for v in _parts(item)]
    if isinstance(value, str) and ' | ' in value:
        return [v.strip() for v in value.split(' | ')]
    return [value]

def _parts_of(relation):
    """A relation's parts as a set of names: each by its profile_id, else its printed name."""
    names = relation.get('participants') or []
    return frozenset(
        ' '.join(str(p.get('profile_id') or p.get('name') if isinstance(p, dict) else p).casefold().split())
        for p in names
    )

def _relations(gold, assemblies):
    """Per relation: the published relations on the sample's pages that match the engineer's."""
    pages = set(gold['pages'])
    published = [
        (r['relation'].split(':')[0].strip(), _parts_of(r))
        for d in (assemblies or {}).get('details') or []
        if d['page'] in pages
        for r in d['relations']
    ]
    found = {}
    for kind in {r['relation'] for r in gold.get('relations', [])} | {k for k, _ in published}:
        wanted = [_parts_of(r) for r in gold.get('relations', []) if r['relation'] == kind]
        given = [parts for k, parts in published if k == kind]
        unused, right = list(given), 0
        for parts in wanted:
            if parts in unused:
                unused.remove(parts)
                right += 1
        found[kind] = dict(right=right, given=len(given), expected=len(wanted))
    return found

def score(gold, data, assemblies=None):
    pages = set(gold['pages'])
    run = {a['profile_id']: a for a in data['articles'] if a.get('profile_id') and pages & set(a.get('pages') or [])}
    want = {a['profile_id']: a for a in gold['articles']}
    found = set(run) & set(want)
    report = dict(articles=dict(right=len(found), given=len(run), expected=len(want)), fields={}, misses=[])
    for field in FIELDS:
        right = given = expected = 0
        for pid in set(run) | set(want):
            wanted = want.get(pid, {})
            gold_value = wanted.get(field, wanted.get('depth')) if field == 'constraint' else wanted.get(field)
            values = _given(run[pid], field) if pid in run else []
            if field == 'names' and gold_value:
                # the engineer's name is in the printed one ('Inner gasket' in 'Inner gasket 9 mm')
                ok = any(set(_key('names', g)) <= set(_key('names', v)) for v in values for g in gold_value)
            else:
                ok = gold_value is not None and any(_key(field, v) == _key(field, gold_value) for v in values)
            expected += gold_value is not None
            given += bool(values) and pid in want  # an article the engineer did not list is counted above
            right += ok
            if (gold_value is not None or values) and not ok and pid in want:
                report['misses'].append(dict(profile_id=pid, field=field, expected=gold_value, given=values))
        report['fields'][field] = dict(right=right, given=given, expected=expected)
    relations = _relations(gold, assemblies) if gold.get('relations') else {}
    report['relations'] = relations or 'the sample lists no relations'
    for part in [report['articles'], *report['fields'].values(), *(relations.values())]:
        part['precision'] = round(part['right'] / part['given'], 3) if part['given'] else None
        part['recall'] = round(part['right'] / part['expected'], 3) if part['expected'] else None
    return report

def find_run(folder):
    """The run folder holding data/article_db.json: the folder itself (a side tool's --out also mirrors the run
    it worked on, older, under it), or the latest one under it."""
    folder = Path(folder)
    if (folder / 'data' / 'article_db.json').exists():
        return folder
    found = sorted(folder.glob('**/data/article_db.json'), key=lambda p: p.stat().st_mtime)
    if not found:
        raise SystemExit(f'no data/article_db.json under {folder} (wrong folder, or the run stopped before publishing)')
    return found[-1].parent.parent

def main(argv=None):
    gold_path, run = argv or sys.argv[1:]
    data = find_run(run) / 'data' / 'article_db.json'
    assembly = data.parent / 'relation_db.json'
    if not assembly.exists():  # a run made before the rename
        assembly = data.parent / 'assembly_db.json'
    assemblies = json.loads(assembly.read_text('utf-8')) if assembly.exists() else None
    report = score(
        json.loads(Path(gold_path).read_text(encoding='utf-8')), json.loads(data.read_text('utf-8')), assemblies
    )
    cost = data.parent.parent / 'cost_summary.json'
    if cost.exists():
        report['cost_summary'] = json.loads(cost.read_text(encoding='utf-8'))
    print(json.dumps(report, indent=1, ensure_ascii=False))

if __name__ == '__main__':
    main()
