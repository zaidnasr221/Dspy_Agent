from facade_dspy.knowledge import rules
from facade_dspy.output.relationship_status import canonical_id


def _reviewed_corrections(document_hash):
    return rules.knowledge('reviewed_corrections').get(document_hash, {})


def _matches_ranges(box, ranges):
    return all(low <= box[index] <= high for index, low, high in ranges)


def reviewed_mirror_article(document_hash, page, nodes):
    """Apply a reviewed identity match only to its exact source revision."""
    correction = _reviewed_corrections(document_hash).get('mirror')
    if not correction or page != correction['page']:
        return None
    anchors = [
        node
        for node in nodes
        if rules.article_key(node.get('article_id') or '') == correction['article_id']
        and _matches_ranges(node['bbox'], correction['anchor_ranges'])
    ]
    if len(anchors) != 1:
        return None
    candidates = [
        node
        for node in nodes
        if not node.get('article_id')
        and node['detail_id'] == anchors[0]['detail_id']
        and rules.norm(node['label']) in correction['labels']
        and _matches_ranges(node['bbox'], correction['candidate_ranges'])
    ]
    return candidates[0]['id'] if len(candidates) == 1 else None


def apply_reviewed_dimensions(document_hash, measurements, entities):
    """Apply source-scoped reviewed endpoints while retaining original observations."""
    corrections = _reviewed_corrections(document_hash)
    by_id = {entity['canonical_id']: entity for entity in entities}
    reviewed = []
    for measurement in measurements:
        page = measurement['provenance']['pdf_page']
        name, value = measurement['property'], measurement['value']
        subject = measurement['canonical_subject_id']
        for rule in corrections.get('rename', []):
            if (
                page in rule['pages']
                and name == rule['property']
                and value == rule['value']
                and rules.family(by_id.get(subject, {})) == rule['family']
            ):
                measurement['property'] = rule['new_property']
        for rule in corrections.get('dimensions', []):
            observed = value[0] if rule.get('first_value') and isinstance(value, list) and value else value
            if page != rule['page'] or name != rule['property'] or observed != rule['value']:
                continue
            if rule.get('first_value') and not isinstance(value, list):
                continue
            owners = [
                entity
                for entity in entities
                if entity['canonical_detail_id'] == subject and entity.get('article_id') == rule['article_id']
            ]
            if len(owners) != 1:
                continue
            owner = owners[0]
            reviewed.append(
                dict(
                    measurement,
                    subject=owner['id'],
                    canonical_subject_id=owner['canonical_id'],
                    canonical_id=canonical_id('measurement', measurement['canonical_id'], 'reviewed-depth'),
                    property='depth',
                    value=float(rule['value']),
                    bound='exact',
                    evidence=str(rule['value']),
                    provenance=dict(
                        measurement['provenance'],
                        bbox=rule.get('bbox', measurement['provenance']['bbox']),
                        reading_method='Reviewed PDF dimension endpoints',
                    ),
                )
            )
    measurements.extend(reviewed)
