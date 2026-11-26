import re
from collections import Counter, defaultdict
from facade_dspy.knowledge import rules
from facade_dspy.core.storage import objecthash


def literal_article(value, kind, profile=None):
    """Literal component article test (generic rules; 'profile' is accepted for old callers and ignored)."""
    return rules.literal_article(value, kind)


WHOLE_PAGE = [0, 0, 1, 1]


def _inside(box, scope, tolerance):
    """Centre of an evidence box lies within the region scope (normalised page coordinates)."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return scope[0] - tolerance <= x <= scope[2] + tolerance and scope[1] - tolerance <= y <= scope[3] + tolerance


def _no_locator(box):
    return not box or box == WHOLE_PAGE or box[0] == box[2] or box[1] == box[3]


def relationship_status(
    relation, source, target, disputed, profile=None, scope=None, verification='not_checked', nodes=None
):
    """Strict graph eligibility. Every relationship stays a proposal; only 'proposed' ones are graph-eligible.

    invalid    – self reference, a non-component endpoint, or rejected by relationship verification
    unresolved – unrecognised predicate, unresolved endpoint, inferred basis, no quoted evidence,
                 evidence outside the region, or not (yet) confirmed by relationship verification
    disputed   – otherwise acceptable, but the model source check reported an error in this region
    verification: 'supported' | 'unsupported' | 'uncertain' | 'missing', or 'not_checked' to skip that gate.
    """
    invalid = []
    unresolved = []
    predicate = rules.canonical_predicate(relation['predicate'])
    if relation['source'] == relation['target']:
        invalid.append('self_reference')
    for side, node in (('source', source), ('target', target)):
        kind = re.sub(r'[\s-]+', '_', (node.get('kind') or '').strip().casefold())
        if kind == 'unresolved_reference':
            unresolved.append(side + '_unresolved_reference')
        elif kind in rules.NON_COMPONENT_KINDS:
            invalid.append(f'{side}_is_{kind}')
        if side == 'target' and predicate == 'fastened_by' and kind in {'glass', 'gasket', 'sealant'}:
            invalid.append('fastened_by_target_is_not_fastener')
    if predicate is None:
        unresolved.append('unrecognized_predicate')
    if relation['basis'] not in rules.OBSERVED_BASES:
        unresolved.append('inferred_not_observed')
    if not (relation.get('evidence') or '').strip():
        unresolved.append('no_relationship_evidence')
    if predicate in ('other', 'contacts') and not (relation.get('relation_clarification') or '').strip():
        unresolved.append('other_relation_without_clarification')
    if (
        relation.get('fastener_id')
        and relation.get('fastener_id') in (relation['source'], relation['target'])
        and predicate != 'fastened_by'
    ):
        invalid.append('fastener_is_an_endpoint_of_its_own_fixing')
    if relation.get('fixing_evidence') in {'alignment', 'fixing_location'} or (
        predicate == 'fixed_to'
        and relation['basis'] == 'drawing_reading'
        and relation.get('fastener_id')
        and not relation.get('engages_in')
        and relation.get('fixing_evidence') != 'engagement'
    ):
        unresolved.append('fixing_engagement_not_established')
    participants = [p['node_id'] for p in relation.get('participants') or []]
    if participants and (
        len(participants) != len(set(participants))
        or not {relation['source'], relation['target']}.issubset(participants)
    ):
        unresolved.append('invalid_assembly_participant_set')
    if nodes is not None:
        path = [*participants, *(relation.get('passes_through') or [])]
        path.extend(relation[field] for field in ('fastener_id', 'engages_in') if relation.get(field))
        if any(ref not in nodes or nodes[ref].get('detail_id') != source.get('detail_id') for ref in path):
            unresolved.append('assembly_reference_outside_detail')
        for issue in rules.assembly_issues(relation, nodes):
            if issue in {'fastener_id_not_a_fastener', 'fastener_in_its_own_path', 'repeated_part_in_fastener_path'}:
                unresolved.append(issue)
        for offset in relation.get('distance_offsets') or []:
            if (
                not all((offset.get(field) or '').strip() for field in ('from_datum', 'to_datum', 'evidence'))
                or _no_locator(offset.get('bbox'))
                or (scope and not _inside(offset['bbox'], scope, rules.SCOPE_TOLERANCE))
            ):
                unresolved.append('fixing_offset_evidence_unresolved')
                break
    if scope is not None:
        box = relation.get('bbox')
        if _no_locator(box):
            unresolved.append('no_evidence_locator')
        elif not _inside(box, scope, rules.SCOPE_TOLERANCE):
            unresolved.append('evidence_outside_region')
        for side, node in (('source', source), ('target', target)):
            box = node.get('bbox')
            if _no_locator(box):
                unresolved.append(side + '_no_evidence_locator')
            elif not _inside(box, scope, rules.SCOPE_TOLERANCE):
                unresolved.append(side + '_outside_region')
        if source.get('detail_id') and target.get('detail_id') and source['detail_id'] != target['detail_id']:
            unresolved.append('endpoints_in_different_details')
    if verification == 'unsupported':
        invalid.append('rejected_by_relationship_verification')
    elif verification == 'uncertain':
        unresolved.append('relationship_verification_uncertain')
    elif verification == 'missing':
        unresolved.append('relationship_not_verified')
    reasons = invalid + unresolved + (['model_source_check_reported_error'] if disputed else [])
    status = 'invalid' if invalid else 'unresolved' if unresolved else 'disputed' if disputed else 'proposed'
    return status, reasons


def _mentions(text, token):
    """Whole-token, case-insensitive mention; digit-group spacing is ignored ('235 547' == '235547')."""
    token = re.sub(r'(?<=\d)[ \u00a0]+(?=\d)', '', str(token or '').strip())
    return (
        len(token) >= 3
        and re.search(
            r'(?<![A-Za-z0-9_])(?<![A-Za-z0-9_][./-])' + re.escape(token) + r'(?![A-Za-z0-9_]|[./-][A-Za-z0-9])',
            text,
            re.I,
        )
        is not None
    )


def _overlap(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _tagged_claim(finding):
    match = re.match(r'^\s*relationship\s+(r[1-9][0-9]*)\s*:', finding.get('message') or '', re.I)
    return match[1].lower() if match else None


def finding_claims(finding, relations, nodes):
    """Use explicit claim IDs, with conservative endpoint matching for older findings."""
    tagged = _tagged_claim(finding)
    if tagged is not None:
        return {tagged} if int(tagged[1:]) <= len(relations) else set()
    text = re.sub(r'(?<=\d)[ \u00a0]+(?=\d)', '', finding.get('message') or '')
    if not re.search(r'\b(?:relationships?|edges?|touch(?:es)?|contact)\b', text, re.I):
        return set()

    def mentions(node):
        return {rules.article_key(t).casefold() for t in (node['id'], node.get('article_id')) if _mentions(text, t)}

    box = finding.get('bbox')
    matches = []
    for i, r in enumerate(relations):
        if not _no_locator(box) and not _overlap(r['bbox'], box):
            continue
        left, right = (mentions(nodes[r[side]]) for side in ('source', 'target'))
        if r['source'] != r['target'] and any(a != b for a in left for b in right):
            matches.append((rules.claim_id(i), r))
    named = [
        c for c, r in matches if any(_mentions(text, p) for p in (r['predicate'], r['predicate'].replace('_', ' ')))
    ]
    return set(named or [c for c, _ in matches])


def disputed_claims(findings, relations, nodes):
    return set().union(
        *(
            finding_claims(f, relations, nodes)
            for f in findings
            if f['severity'] == 'error' or (f['severity'] == 'question' and _tagged_claim(f))
        )
    )


def unresolved_errors(findings, relations, nodes, decisions):
    """Only explicit single-claim errors can be cleared: by a committed rejection, or because the relation
    has a part with no printed article ID and so is never published (the error stays a question)."""

    def unpublished(claim):
        r = relations[int(claim[1:]) - 1]
        ends = [r['source'], r['target'], *(p['node_id'] for p in r.get('participants') or [])]
        return any(
            not rules.literal_article(nodes.get(i, {}).get('article_id'), nodes.get(i, {}).get('kind', ''))
            for i in ends
        )

    return [
        f
        for f in findings
        if f['severity'] == 'error'
        and not (
            (claim := _tagged_claim(f))
            and claim in finding_claims(f, relations, nodes)
            and (decisions.get(claim) == 'unsupported' or unpublished(claim))
        )
    ]


def _relationship_evidence_key(relation):
    return (
        relation['source'],
        rules.canonical_predicate(relation['predicate']),
        relation['target'],
        relation['basis'],
        relation['condition'],
        tuple(relation['bbox']),
        (relation.get('evidence') or '').strip(),
        objecthash(
            dict(
                participants=sorted((p['node_id'], p['role']) for p in relation.get('participants') or []),
                fastener=relation.get('fastener_id'),
                path=relation.get('passes_through') or [],
                engagement=relation.get('engages_in'),
                offsets=relation.get('distance_offsets') or [],
            )
        ),
    )


_VISIBLE_CONTACT = re.compile(
    r"^the (?:[\w/-]+ ){0,6}(?:meets|abuts|touches|contacts|lies against|reaches) "
    r"(?:the |profile |glass\b|pane\b)",
    re.I,
)


def verified_contacts(relations, verdicts, decisions, disputed, scope):
    """Retain a positively observed interface when the mechanism was uncertain."""
    evidence = defaultdict(list)
    for verdict in verdicts:
        evidence[verdict.get('claim_id')].append(verdict)
    occupied = {
        (frozenset((r['source'], r['target'])), r['condition'])
        for i, r in enumerate(relations)
        if decisions.get(rules.claim_id(i)) in {'supported', 'unsupported'} or rules.claim_id(i) in disputed
    }
    contacts = []
    for i, relation in enumerate(relations):
        ident = rules.claim_id(i)
        pair = (frozenset((relation['source'], relation['target'])), relation['condition'])
        if (
            pair in occupied
            or decisions.get(ident) != 'uncertain'
            or rules.canonical_predicate(relation['predicate']) not in {'seals_against', 'bonded_to'}
        ):
            continue
        checks = evidence[ident]
        if len(checks) != 1 or rules.relation_key(checks[0]) != rules.relation_key(relation):
            continue
        check = checks[0]
        box, reason = check['bbox'], check['reason'].strip()
        observed = check.get('observed_contact')
        # Older receipts often state the observation in a positive opening clause.
        if observed is None:
            clause = re.split(r'[,;]|\bbut\b|\bwithout\b', reason, maxsplit=1)[0]
            observed = bool(_VISIBLE_CONTACT.match(clause)) and not re.search(
                r'\b(?:may|might|appears?|possibly|unclear|not|seems?)\b', clause, re.I
            )
        if (
            not observed
            or not reason
            or _no_locator(box)
            or not _inside(box, scope, rules.SCOPE_TOLERANCE)
            or not _overlap(box, relation['bbox'])
        ):
            continue
        contacts.append(
            dict(
                source=relation['source'],
                predicate='contacts',
                target=relation['target'],
                basis='drawing_reading',
                condition=relation['condition'],
                bbox=box,
                evidence=reason,
                relation_clarification='Visible physical contact',
                evidence_status='visual',
                recovered_from_claim=ident,
            )
        )
        occupied.add(pair)
    return contacts


_INSERTION_HOST = re.compile(
    r'^The chamber containing (?:[a-z-]+ )*([A-Z0-9-]+) belongs to [^,]+? ([A-Z0-9-]+), not\b', re.I
)


def verified_insertions(relations, verdicts, decisions, disputed, scope, nodes):
    """Recover an insertion when the verifier explicitly identifies the corrected chamber."""
    occupied = {
        (r['source'], r['target'], r['condition'])
        for r in relations
        if rules.canonical_predicate(r['predicate']) == 'inserted_into'
    }
    claims = {rules.claim_id(i): r for i, r in enumerate(relations)}
    insertions = []
    counts = Counter(v.get('claim_id') for v in verdicts)
    for check in verdicts:
        ident = check.get('claim_id')
        relation = claims.get(ident)
        if (
            not relation
            or counts[ident] != 1
            or ident in disputed
            or not check['reason'].strip()
            or decisions.get(ident) != 'unsupported'
            or rules.canonical_predicate(relation['predicate']) != 'inserted_into'
            or rules.relation_key(check) != rules.relation_key(relation)
        ):
            continue
        source = nodes[relation['source']]
        article = check.get('observed_insertion_target')
        if not article:
            match = _INSERTION_HOST.match(check['reason'].strip())
            if not match or rules.article_key(source.get('article_id') or '') != rules.article_key(match[1]):
                continue
            article = match[2]
        targets = [
            node['id']
            for node in nodes.values()
            if node['detail_id'] == source['detail_id']
            and node.get('article_id')
            and rules.article_key(node['article_id']) == rules.article_key(article)
        ]
        box = check['bbox']
        if len(targets) != 1 or _no_locator(box) or not _inside(box, scope, rules.SCOPE_TOLERANCE):
            continue
        target = targets[0]
        key = (source['id'], target, relation['condition'])
        if key in occupied or not _overlap(box, relation['bbox']) or not _overlap(box, nodes[target]['bbox']):
            continue
        occupied.add(key)
        insertions.append(
            dict(
                source=source['id'],
                predicate='inserted_into',
                target=target,
                basis='drawing_reading',
                condition=relation['condition'],
                bbox=box,
                evidence=check['reason'],
                evidence_status='visual',
                recovered_from_claim=ident,
            )
        )
    return insertions


def canonical_id(kind, *scope):
    """Build deterministic typed keys from separate scope segments."""
    return kind + ':' + objecthash([kind, *scope])


def occurrence_keys(items, content):
    """Content-addressed local keys; identical records get a stable occurrence suffix."""
    seen = defaultdict(int)
    keys = []
    for item in items:
        signature = objecthash(content(item))
        seen[signature] += 1
        keys.append((signature, seen[signature]))
    return keys
