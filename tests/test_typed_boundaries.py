from facade_dspy.knowledge import rules
from facade_dspy.extraction import dspy_steps
from pydantic import BaseModel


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
        def execute(self, task, prompt, schema, folder, heartbeat):
            heartbeat()
            assert task == 'identity' and prompt == 'read identity'
            assert schema == Identity.model_json_schema()
            return dict(output=dict(manufacturer='Example', system_name='Test'), cost_usd=0.02, raw_response='receipt')

    ticks = []
    result = dspy_steps.execute_typed(
        Backend(), 'identity', 'read identity', Identity, tmp_path, lambda: ticks.append(1)
    )
    assert result['cost_usd'] == 0.02 and result['raw_response'] == 'receipt' and ticks == [1]
    assert result['output']['manufacturer'] == 'Example'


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
