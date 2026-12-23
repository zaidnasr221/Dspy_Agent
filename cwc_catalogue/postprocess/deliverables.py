"""Catalogue deliverables of the classification process.

ARTICLE DB : one record per article (profile_id) across the whole catalogue, with
             profile_id, profile_role, depth, edge_spacing, spacing, quantity, material, finish,
             color and all else found ('other'); every value keeps its evidence.
RELATION DB: every published relation (verified, or name with name on the static rules: clamped, bonded, fixed,
             supported, movement, insertion, sealed, composed, used_with, other + clarification) with fastener_assigned
             for 'fixed' only, and each detail with relations or angles, with the angles printed in it.

Built only from validated per-detail outputs, so nothing here is new extraction: it is the
merge of what each detail proved. Disagreeing values are never averaged or chosen silently:
every other value is listed in 'conflicts' with its page; the article's printed role keeps the first
source's name on a conflict, and the article table hides any other conflicted value.
"""

from collections import defaultdict
from copy import deepcopy

from pydantic import ValidationError

from cwc_catalogue.contracts.schema import CatalogueArticle, validate_deliverables
from cwc_catalogue.knowledge.fields import ARTICLE_FIELDS
from cwc_catalogue.postprocess.composites import _compact_ids, _composed, _confirm_infills, _infills_used_with
from cwc_catalogue.postprocess.counts import _length_rule, _quantity_text
from cwc_catalogue.postprocess.merge import _merge
from cwc_catalogue.postprocess.scope import non_curtain_wall, page_share
from cwc_catalogue.postprocess.sizes import (
    _offset_depth,
    _printed_angle,
    _printed_constraint,
    _size_conflicts_once,
    _sizes_taken,
)

FIELDS = ARTICLE_FIELDS

def _key(row, output):
    if row['profile_id']:
        return 'id:' + row['profile_id']
    # A part without a printed ID cannot be matched across details: it stays its own record.
    return f"local:{output['detail_id']}:{row['occurrence_id'] or row['label']}"

def _out_of_scope_outputs(outputs):
    """Details that show doors, windows, vents or their hardware (not curtain wall)."""
    by_page = defaultdict(list)
    for output in outputs:
        by_page[output['page']].append(output)
    found = set()
    for items in by_page.values():
        # the rows of a table have no title of their own: they follow the details of their page
        details = [o for o in items if not o['detail_id'].startswith('table-row:')]
        hits = [o for o in details if non_curtain_wall(o.get('title'))]
        found.update(id(o) for o in (items if hits and len(hits) >= page_share() * len(details) else hits))
    return found

def out_of_scope_ids(outputs):
    """Detail IDs and occurrence IDs of door/window/vent details: their facts stay out of the table."""
    outside = _out_of_scope_outputs(outputs)
    ids = set()
    for output in outputs:
        if id(output) in outside:
            ids.add(output['detail_id'])
            ids.update(row['occurrence_id'] for row in output['article_database'] if row.get('occurrence_id'))
    return ids

def _detail_ref(output):
    return dict(page=output['page'], kind='detail', bbox=None, text=output.get('title'))

def _out_of_scope_row(row, output):
    row = deepcopy(row)
    evidence = [_detail_ref(output)]
    row['other'] = dict(row.get('other') or {})
    if row['profile_role'] != 'other':
        row['other']['model_role'] = dict(value=row['profile_role'], evidence=evidence)
    row['other']['scope'] = dict(value='non_curtain_wall', evidence=evidence)
    row['profile_role'] = 'other'
    return row

def build(catalogue, outputs, issues=None):
    """(article_db, relation_db) for one catalogue, validated against the deliverable contract. An article that
    breaks the contract is left out with its relations, never the whole catalogue: why, in issues (a list)."""
    outside = _out_of_scope_outputs(outputs)
    aliases = _compact_ids(outputs)
    grouped, order, in_scope = {}, [], defaultdict(bool)
    for output in outputs:
        for row in output['article_database']:
            if row['profile_id'] in aliases:
                row = dict(row, profile_id=aliases[row['profile_id']])
            if id(output) in outside:
                row = _out_of_scope_row(row, output)
            key = _key(row, output)
            in_scope[key] |= id(output) not in outside
            if key not in grouped:
                grouped[key] = []
                order.append(key)
            grouped[key].append((row, output))
    articles = [_merge(grouped[key]) for key in order]
    drawn_infills = [(article, article.pop('drawn_infills')) for article in articles]
    for article, key in zip(articles, order):
        if in_scope[key]:
            # Seen in a curtain-wall detail: keep its curtain-wall role, drop the out-of-scope notes.
            for name in ('scope', 'model_role'):
                article['other'].pop(name, None)
            article['conflicts'] = [c for c in article['conflicts'] if c['field'] not in ('scope', 'model_role')]
        else:
            article['conflicts'] = [c for c in article['conflicts'] if c['field'] != 'model_role']
        _quantity_text(article)
        _length_rule(article)
        _printed_constraint(article, grouped[key])
        _printed_angle(article, grouped[key])
        _offset_depth(article, grouped[key])
        _size_conflicts_once(article)
        _sizes_taken(article)
        # the description is the printed role's source: its question is the printed role's (review 2026-12-16)
        article['conflicts'] = [c for c in article['conflicts'] if c['field'] != 'description']
        for field in FIELDS:
            extra, core = article['other'].get(field), article.get(field)
            if extra and core and extra['value'] == core['value']:
                del article['other'][field]
    dropped = set()
    for article in list(articles):
        try:
            CatalogueArticle.model_validate(article)
        except ValidationError as error:
            articles.remove(article)
            dropped |= {article.get('profile_id'), article.get('label')} - {None}
            if issues is not None:
                why = ' '.join(str(error).split())
                issues.append(f"{article.get('profile_id') or article.get('label')}: left out, {why}")
    labels = {a['label'] for a in articles}
    numbered = {a['profile_id'] for a in articles if a.get('profile_id')}
    composed = _composed(outputs, aliases, numbered)
    groups = [
        (r['participants'][0]['article'], {p['article'] for p in r['participants']})
        for items in composed.values()
        for r in items
    ]
    assemblies = []
    for output in outputs:
        for item in [*output['assembly_database'], *composed.get(id(output), [])]:
            item = deepcopy(item)
            for participant in item['participants']:
                participant['article'] = aliases.get(participant['article'], participant['article'])
            parts = {p['article'] for p in item['participants']}
            if item['relation'] == 'used_with' and any(whole in parts and parts <= group for whole, group in groups):
                continue  # the parts of a composite article are its 'composed' relation, not used with it too
            fastener = item.get('fastener_assigned')
            if fastener and fastener.get('article_id') in aliases:
                fastener['article_id'] = aliases[fastener['article_id']]
            if dropped & {p['article'] for p in item['participants']}:
                continue  # a relation of an article left out
            assemblies.append(dict(item, catalogue=catalogue, detail_title=output.get('title')))
    # Each detail with relations or angles: where it is, its system and the angles printed in it.
    details = []
    for output in outputs:
        angles = deepcopy(output.get('angles') or [])
        for angle in angles:
            for part in angle.get('between') or []:
                part['article'] = aliases.get(part['article'], part['article'])
            if dropped & {p['article'] for p in angle.get('between') or []}:
                angle['between'] = None  # a part left out: the angle is kept for the detail
        if output['assembly_database'] or composed.get(id(output)) or angles:
            details.append(
                dict(
                    detail_id=output['detail_id'],
                    page=output['page'],
                    detail_title=output.get('title'),
                    view_type=output.get('view_type'),
                    position=output.get('position'),
                    system=(output.get('system') or {}).get('type'),
                    angles=angles,
                )
            )
    _infills_used_with(articles, assemblies)
    for article, drawn in drawn_infills:  # once every infill the tables give the parts is known
        if drawn:
            _confirm_infills(article, drawn)
    # A participant without a printed ID is named by its label; keep it resolvable in the Article DB.
    missing = (
        {p['article'] for a in assemblies for p in a['participants']}
        | {p['article'] for d in details for a in d['angles'] for p in a.get('between') or []}
    ) - (labels | {a['profile_id'] for a in articles})
    if missing:
        raise ValueError(f'Assembly participants missing from the Article DB: {sorted(missing)}')
    return validate_deliverables(
        dict(catalogue=catalogue, articles=articles), dict(catalogue=catalogue, assemblies=assemblies, details=details)
    )
