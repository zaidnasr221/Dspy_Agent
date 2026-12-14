"""A relation with no numbered part (class with class) is published when every part is named in print."""

from types import SimpleNamespace

from cwc_catalogue.output.readings import Collected, _add_relations

BOX = [0.1, 0.1, 0.2, 0.2]

def _status(predicate='inserted_into', **nodes):
    """The relationship_status of a -inserted_into-> b with no verification verdict."""
    node = dict(detail_id='d', label='x', material=None, quantity=None, callout=None, bbox=BOX)
    node_map = {key: dict(node, id=key, **value) for key, value in nodes.items()}
    relation = dict(source='a', target='b', predicate=predicate, basis='drawing_reading', condition=None, bbox=BOX)
    relation['evidence'] = 'seen'
    region = SimpleNamespace(
        value=dict(relations=[relation]),
        unit=dict(bbox=[0, 0, 1, 1]),
        uid='u',
        provenance=lambda box: dict(bbox=box),
        key=lambda *local: repr(local),
        entity_keys={key: key for key in node_map},
        node_map=node_map,
    )
    found = Collected()
    _add_relations(region, {}, {}, {}, found)
    [read] = found.relations
    return read['relationship_status'], read['status_reasons'], len(found.questions)

def test_a_relation_between_two_named_parts_passes_without_verification():
    named = dict(article_id=None, kind='gasket', evidence_status='explicit')
    assert _status(a=named, b=dict(named, kind='profile'))[0] == 'proposed'

def test_the_infill_counts_as_a_named_part():
    gasket = dict(article_id=None, kind='gasket', evidence_status='explicit')
    assert _status(a=gasket, b=dict(article_id=None, kind='glass', evidence_status='visual'))[0] == 'proposed'
    assert _status(a=gasket, b=dict(article_id=None, kind='Glass', evidence_status='visual'))[0] == 'proposed'

def test_a_part_read_from_the_drawing_only_keeps_a_class_relation_unpublished_and_unasked():
    gasket = dict(article_id=None, kind='gasket', evidence_status='explicit')
    status, reasons, questions = _status(a=gasket, b=dict(article_id=None, kind='profile', evidence_status='visual'))
    assert status == 'unresolved' and 'parts_not_printed' in reasons and questions == 0

def test_a_relation_with_a_numbered_part_still_needs_verification():
    gasket = dict(article_id=None, kind='gasket', evidence_status='explicit')
    status, _, questions = _status(a=gasket, b=dict(article_id='32477', kind='profile', evidence_status='explicit'))
    assert status == 'unresolved' and questions == 1

def test_a_drawn_other_or_contact_between_names_is_not_published_without_a_verifier():
    named = dict(article_id=None, kind='gasket', evidence_status='explicit')
    glass = dict(article_id=None, kind='glass', evidence_status='visual')
    assert _status('contacts', a=named, b=glass)[0] == 'unresolved'
    assert _status('other', a=named, b=glass)[0] == 'unresolved'
