from facade_dspy.knowledge import rules
from facade_dspy.extraction import dspy_steps
from facade_dspy.extraction.typed_reply import execute_typed
from pydantic import BaseModel, ConfigDict, ValidationError
import pytest

class Identity(BaseModel):
    manufacturer: str
    system_name: str

def test_located_quote_requires_transcription_inside_detail():
    spans = [dict(text='max 300 mm', bbox=[0.2, 0.2, 0.3, 0.3])]
    assert rules.located_quote('300 mm', spans, [0.1, 0.1, 0.5, 0.5])
    assert not rules.located_quote('400 mm', spans, [0.1, 0.1, 0.5, 0.5])
    assert not rules.located_quote('300 mm', spans, [0.6, 0.6, 0.9, 0.9])
    assert not rules.located_quote('300 mm', [dict(text='300 mm')], [0, 0, 1, 1])

def test_typed_boundary_preserves_backend_receipt_and_task(tmp_path):
    class Backend:
        def execute(self, task, prompt, schema, folder):
            assert task == 'identity' and prompt == 'read identity'
            assert schema == Identity.model_json_schema()
            return dict(output=dict(manufacturer='Example', system_name='Test'), cost_usd=0.02, raw_response='receipt')

    result = execute_typed(Backend(), 'identity', 'read identity', Identity, tmp_path)
    assert result['cost_usd'] == 0.02 and result['raw_response'] == 'receipt'
    assert result['output']['manufacturer'] == 'Example'

def test_an_empty_unknown_key_is_dropped_from_the_reply_and_a_wrong_reply_still_fails(tmp_path):
    class Strict(BaseModel):
        model_config = ConfigDict(extra='forbid')
        unit_id: str

    class Backend:
        def __init__(self, output):
            self.output = output

        def execute(self, task, prompt, schema, folder):
            return dict(output=self.output, raw_response='receipt')

    # the caller validates the returned output again: it must be the cleaned one (#404)
    result = execute_typed(Backend(dict(unit_id='p22', surprise=None)), 'extraction', 'read', Strict, tmp_path)
    assert result == dict(output=dict(unit_id='p22'), raw_response='receipt')
    Strict.model_validate(result['output'])
    with pytest.raises(ValidationError):  # an unknown key with a value is still a wrong reply
        execute_typed(Backend(dict(unit_id='p22', surprise='x')), 'extraction', 'read', Strict, tmp_path)

def test_spacing_reward_rejects_unlocated_quote():
    import dspy

    pred = dspy.Prediction(reading=dspy_steps.PieceSpacing(spacing=dict(value=300, unit='mm'), evidence='300 mm'))
    assert dspy_steps.spacing_reward(dict(piece=dict(page_text='300 mm')), pred) == 0

def test_located_evidence_survives_completion(tmp_path):
    from helpers.dspy_steps import output, GOOD, SPANS, Backend
    from copy import deepcopy

    result, _ = dspy_steps.complete(
        [output()],
        Backend(deepcopy(GOOD)),
        tmp_path,
        {},
        {7: '150 mm max. 300 mm offset 10 mm'},
        page_spans=SPANS,
        detail_boxes={'d7': [0, 0, 1, 1]},
    )
    toggle = result[0]['article_database'][0]
    assert toggle['spacing']['evidence'][0]['bbox'] == SPANS[7][0]['bbox']

def test_proposal_boxes_use_exported_detail_identity():
    from facade_dspy.output.relationship_status import canonical_id

    record = dict(
        unit=dict(unit_id='u'),
        metadata=dict(source_sha256='abc'),
        extraction=dict(details=[dict(id='d', bbox=[0.1, 0.1, 0.5, 0.5])]),
    )
    assert dspy_steps.proposal_boxes(record) == {canonical_id('detail', 'pdf:abc', 'u', 'd'): [0.1, 0.1, 0.5, 0.5]}

def test_spacing_reward_rejects_unprinted_units_and_bounds():
    import dspy

    located = dict(page_text='300 mm', bbox=[0, 0, 1, 1], source_text=[dict(text='300 mm', bbox=[0.1, 0.1, 0.2, 0.2])])
    for unit in ('cm', 'm'):
        pred = dspy.Prediction(reading=dspy_steps.PieceSpacing(spacing=dict(value=300, unit=unit), evidence='300 mm'))
        assert dspy_steps.spacing_reward(dict(piece=located), pred) == 0
    pred.reading = dspy_steps.PieceSpacing(spacing=dict(value=300, unit='mm', bound='maximum'), evidence='300 mm')
    assert dspy_steps.spacing_reward(dict(piece=located), pred) == 0
    pred.reading = dspy_steps.PieceSpacing(spacing=dict(value=-300, unit='mm'), evidence='300 mm')
    assert dspy_steps.spacing_reward(dict(piece=located), pred) == 0
