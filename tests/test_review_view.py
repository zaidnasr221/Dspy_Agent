from copy import deepcopy
import pytest
from facade_dspy.catalogue import deliverables
from facade_dspy.contracts import schema
from facade_dspy.contracts.contract_files import CONTRACTS
from helpers.contracts import detail


def databases():
    return deliverables.build('test', [schema.validate_output(detail())])


def test_review_schema_registered_and_validates_projection():
    adb, sdb = databases()
    view = deliverables.review_view(adb, sdb)
    assert CONTRACTS['review'] is schema.ReviewView
    schema.ReviewView.model_validate(view)
    # Internal metadata inside 'other' is refused by the review contract's own rule ...
    bad = deepcopy(view)
    bad['articles'][0]['other']['bbox'] = '0 0 1 1'
    with pytest.raises(ValueError, match='Internal metadata is not reviewer data'):
        schema.ReviewView.model_validate(bad)
    # ... and an unknown top-level key by the model itself (extra='forbid').
    bad = deepcopy(view)
    bad['articles'][0]['bbox'] = [0, 0, 1, 1]
    with pytest.raises(ValueError, match='Extra inputs are not permitted'):
        schema.ReviewView.model_validate(bad)


def test_review_relations_ids_unknown_labels_and_optional_keys():
    adb, sdb = databases()
    sdb['assemblies'][0]['fastener_assigned'].update(article_id=None, type=None)
    sdb['assemblies'][0]['participants'].append(dict(article='Screw', role='fastener'))
    view = deliverables.review_view(adb, sdb)
    assert [a['profile_id'] for a in view['articles']] == ['A1', 'A2']
    for article in view['articles']:
        assert len(article['relations']) == 1
        rel = article['relations'][0]
        assert 'Screw' in rel['with']
        assert not {'fastener', 'system', 'conflicts'} & set(rel)
    assert all('conflicts' not in a for a in view['articles'])
    forbidden = {
        'bbox',
        'evidence',
        'sources',
        'occurrence_id',
        'detail_id',
        'assembly_id',
        'evidence_status',
        'inference_reason',
    }

    def check(value):
        if isinstance(value, dict):
            assert not forbidden & value.keys()
            for child in value.values():
                check(child)
        elif isinstance(value, list):
            for child in value:
                check(child)

    check(view)


def test_review_formatting_is_exact_and_deterministic():
    adb, sdb = databases()
    part = adb['articles'][0]
    part.update(
        depth=dict(value=6.0, unit='mm', bound='maximum', condition='at end'),
        other=dict(printed_range=dict(value=[5.0, 7.0]), material=dict(value='aluminium'), unknown=dict(value=None)),
        conflicts=['different depth on page 2'],
    )
    view = deliverables.review_view(adb, sdb)
    a = view['articles'][0]
    assert a['depth'] == 'max 6 mm (at end)'
    assert a['other'] == {'printed_range': '5-7'}
    assert a['conflicts'] == part['conflicts']
    assert view == deliverables.review_view(adb, sdb)


def test_review_does_not_round_db_values():
    assert deliverables._review_value(dict(value=1234.567, unit='mm')) == '1234.567 mm'
    assert deliverables._review_value(dict(value=1234567.0, unit='mm')) == '1234567 mm'


def test_review_keeps_same_profile_counterpart_occurrences():
    adb, sdb = databases()
    rel = sdb['assemblies'][0]
    rel['participants'] = [
        dict(article='A1', role='source', occurrence_id='one'),
        dict(article='A1', role='target', occurrence_id='two'),
    ]
    view = deliverables.review_view(adb, sdb)
    assert [r['with'] for r in view['articles'][0]['relations']] == [['A1'], ['A1']]
