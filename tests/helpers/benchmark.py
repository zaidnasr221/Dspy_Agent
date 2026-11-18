"""Gold and predicted inputs for benchmark tests."""

from copy import deepcopy
from helpers.pipeline import page_result


def inputs():
    expected = page_result(1)
    expected['measurements'][0]['unit'] = 'mm'
    truth = {
        'version': 1,
        'cases': [
            {
                'id': 'fixture-top',
                'reviewed_by': 'synthetic fixture author',
                'source_sha256': 'a' * 64,
                'unit_id': 'p0001:top',
                'bbox': [0, 0, 1, 0.5],
                'expected': expected,
            }
        ],
    }
    prediction = {
        'unit': {'unit_id': 'p0001:top', 'pdf_page': 1, 'bbox': [0, 0, 1, 0.5]},
        'metadata': {'source_sha256': 'a' * 64},
        'extraction': deepcopy(expected),
    }
    return truth, prediction
