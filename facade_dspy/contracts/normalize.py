"""Representation repairs only. Original model JSON is always retained separately.

The reply reaching here is already a valid PageResult (backends.typed_reply, then VisualResult): only what the
schema cannot say is repaired - a table whose rows and columns differ in width, and a reference that names no
part or detail of the region. A reference written as a part's ID, article number or label in another letter
case is that part; any other is kept as an unresolved reference (a placeholder part, never a part identity) in
a review bucket, so its relation or measurement is asked about.
"""

import json
import re

# Review bucket normalize() adds for references to a detail that is not on the region; not page content.
UNASSIGNED_DETAIL = 'unassigned_references'
_BOX = [0, 0, 1, 1]

def normalize(parsed):
    data = json.loads(json.dumps(parsed))
    notes = []
    for t in data['tables']:
        width = max([len(t['columns'])] + [len(row['cells']) for row in t['rows']])
        if len(t['columns']) != width or any(len(row['cells']) != width for row in t['rows']):
            notes.append(
                f'Table {t["id"]}: inconsistent widths retained with unknown columns/cells; alignment requires review.'
            )
        t['columns'] += ['Unlabelled column ' + str(i + 1) for i in range(len(t['columns']), width)]
        t['units'] = (t['units'] + [None] * width)[:width]
        for row in t['rows']:
            row['cells'] = [None if x is None else str(x) for x in row['cells']] + [None] * (width - len(row['cells']))
    dids = {d['id'] for d in data['details']}
    unassigned = UNASSIGNED_DETAIL

    def detail(ref):
        if ref in dids:
            return ref
        matches = [x for x in dids if str(x).casefold() == str(ref).casefold()]
        if len(matches) == 1:
            return matches[0]
        if unassigned not in dids:
            title = 'Unassigned source references — review bucket, not a separate drawing'
            data['details'].append(dict(id=unassigned, title=title, drawing_refs=[], bbox=list(_BOX)))
            dids.add(unassigned)
        return unassigned

    for node in data['nodes']:
        node['detail_id'] = detail(node['detail_id'])
    descriptions = {}

    def resolve(ref, box, allow_detail=False):
        ids = {x['id'] for x in data['nodes']}
        if ref in ids or (allow_detail and ref in dids):
            return ref
        text = str(ref or 'Unspecified source entity')
        direct = [
            x
            for x in data['nodes']
            if text.casefold()
            in [str(x['id']).casefold(), str(x.get('article_id') or '').casefold(), (x.get('label') or '').casefold()]
        ]
        if len(direct) == 1:
            return direct[0]['id']
        if text in descriptions:
            return descriptions[text]
        ident = f'anonymous_reference_{len(descriptions) + 1}'
        while ident in ids:
            ident += 'x'
        named_dids = [d for d in dids if d != unassigned]
        explicit = [d for d in named_dids if re.search(r'(?<!\w)' + re.escape(d) + r'(?!\w)', text, re.I)]
        target = explicit[0] if len(explicit) == 1 else named_dids[0] if len(named_dids) == 1 else detail(None)
        data['nodes'].append(
            dict(
                id=ident,
                detail_id=target,
                article_id=None,
                kind='unresolved_reference',
                label=text,
                material=None,
                quantity=None,
                callout=None,
                bbox=box,
            )
        )
        descriptions[text] = ident
        notes.append(
            f'Anonymous reference {text!r} retains an unresolved measurement/relation subject; no part identity inferred.'
        )
        return ident

    for r in data['relations']:
        r['source'] = resolve(r['source'], r['bbox'])
        r['target'] = resolve(r['target'], r['bbox'])
    for m in data['measurements']:
        m['subject'] = resolve(m['subject'], m['bbox'], True)
    for ins in data['instructions']:
        ins['detail_id'] = detail(ins['detail_id'])
    if notes:
        data['unresolved'].append('Representation review: ' + ' '.join(notes))
    return data, {'notes': notes, 'unmapped_fields': []}
