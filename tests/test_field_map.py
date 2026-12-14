"""The field-mapping side tool (extraction/field_map.py): proposals for review, never part of an output."""

import csv
from typing import get_args

def _outputs(**other):
    row = dict(profile_id='A1', label='A1', profile_role='gasket', other=other)
    return [dict(article_database=[row])]

class Backend:
    def __init__(self):
        self.calls = []

    def execute(self, task, prompt, schema, folder):
        from cwc_catalogue.core.storage import read

        self.calls.append(task)
        names = read(folder / 'names.json')
        return dict(output=dict(mappings=[dict(name=n['name'], target='color', reason='t') for n in names]))

def test_the_reply_targets_are_the_fields_a_name_may_go_to():
    from cwc_catalogue.contracts.schema import FieldTarget

    assert set(get_args(FieldTarget)) == {
        'material',
        'finish',
        'color',
        'depth',
        'size',
        'printed_width',
        'printed_height',
        'nominal_size',
        'angle',
        'other',
    }

def test_names_no_field_takes_are_asked_with_a_few_values():
    from cwc_catalogue.extraction.field_map import unknown_names

    outputs = _outputs(
        seal_colour_text=dict(value='Black'), width=dict(value=26, unit='mm'), ix=dict(value=1, unit='cm4')
    )
    names = unknown_names(outputs)
    assert [n['name'] for n in names] == ['ix', 'seal_colour_text']  # width is read by its words
    assert names[1]['examples'] == [dict(value='Black', unit=None, part='gasket')]

def test_an_answered_name_is_not_asked_again_and_the_review_sheet_is_written(tmp_path):
    from cwc_catalogue.extraction.field_map import propose, write_review

    backend, outputs = Backend(), _outputs(seal_colour_text=dict(value='Black'))
    saved = propose(outputs, backend, tmp_path / 'request', {})
    assert saved['seal_colour_text']['target'] == 'color' and backend.calls == ['field_mapping']
    assert propose(outputs, backend, tmp_path / 'request', saved) == saved and backend.calls == ['field_mapping']
    write_review(tmp_path / 'review.csv', saved)
    with (tmp_path / 'review.csv').open(encoding='utf-8-sig') as handle:
        rows = list(csv.DictReader(handle))
    assert rows == [
        dict(name='seal_colour_text', proposed_field='color', reason='t', examples='Black (gasket)', approved='')
    ]
