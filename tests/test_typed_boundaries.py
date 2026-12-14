from cwc_catalogue.knowledge import rules
from cwc_catalogue.backends.typed_reply import execute_typed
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
