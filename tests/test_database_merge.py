from copy import deepcopy
import pytest
from facade_dspy.catalogue import deliverables, articles
from facade_dspy.contracts.schema import validate_output, validate_deliverables
from test_output_contract import detail


def test_unknown_fwr_cannot_have_core_spacing():
    value=detail()
    value['article_database'][0].update(article_type=None,spacing=dict(value=100,unit='mm'))
    with pytest.raises(ValueError,match='pieces'):
        validate_output(value)
    good=validate_output(detail())
    adb,sdb=deliverables.build('test',[good])
    adb['articles'][0].update(article_type=None,spacing=dict(value=100,unit='mm'))
    with pytest.raises(ValueError,match='pieces'):
        validate_deliverables(adb,sdb)


def test_same_number_different_bound_is_a_conflict_and_equal_facts_keep_sources():
    first=validate_output(detail())
    first['article_database'][0]['depth']=dict(value=50,unit='mm',bound='maximum',evidence=[dict(page=42,kind='text',text='max 50')])
    second=deepcopy(first);second.update(page=43,detail_id='d2',assembly_database=[])
    second['article_database'][0]['depth'].update(bound='exact',evidence=[dict(page=43,kind='text',text='50')])
    adb,_=deliverables.build('test',[first,second])
    assert adb['articles'][0]['conflicts']
    second['article_database'][0]['depth']['bound']='maximum'
    adb,_=deliverables.build('test',[first,second])
    assert {s['page'] for s in adb['articles'][0]['depth']['evidence']}=={42,43}


def test_headers_clean_and_aliases_collapse_without_losing_distinct_dimensions():
    assert articles._field_name('Non thermal break — Mullion acces.')=='non_thermal_break_mullion_acces'
    assert articles._field_name('Shape: printed size or range')=='printed_range'
    value=validate_output(detail())
    value['article_database'][0]['other']={
        'shape:_printed_size_or_range':dict(value='5-7',evidence=[]),
        'printed_range':dict(value='5-7',evidence=[]),
        'width':dict(value=26,unit='mm',evidence=[]),
        'height':dict(value=26,unit='mm',evidence=[])}
    adb,_=deliverables.build('test',[value])
    assert set(adb['articles'][0]['other'])=={'printed_range','width','height'}
