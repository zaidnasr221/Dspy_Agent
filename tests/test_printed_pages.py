from facade_dspy.core.page_numbers import infer_printed_pages, margin_page_number, printed_page_map
from facade_dspy.document.source import enrich_printed_page_index
from facade_dspy.core.storage import dump


def test_read_standalone_margin_labels_from_native_and_search_ocr(tmp_path):
    lines = [{'text': '17', 'bbox': [0, .95, .1, .97]},
             {'text': '999', 'bbox': [0, .3, .1, .4]}]
    assert margin_page_number(lines) == '17'
    assert margin_page_number([{'text': '3', 'bbox': [0, .01, .1, .03]}]) == '3'
    dump(tmp_path/'search_ocr_v1/p0020.json', {'method': 'ocr', 'printed_page': '18'})
    index = enrich_printed_page_index(tmp_path, [
        {'pdf_page': 19, 'printed_page': None, 'native_lines': lines},
        {'pdf_page': 20, 'printed_page': None},
        {'pdf_page': 21, 'printed_page': None},
        {'pdf_page': 22, 'printed_page': '20'},
    ])
    assert printed_page_map(index) == {17: 19, 18: 20, 19: 21, 20: 22}
    assert [row.get('printed_page_source') for row in index] == ['native', 'ocr', 'inferred', None]


def test_inference_requires_two_agreeing_reads_and_retracts_if_offsets_conflict():
    rows = [{'pdf_page': 10, 'printed_page': '8'},
            {'pdf_page': 11, 'printed_page': None}]
    assert infer_printed_pages(rows)[1]['printed_page'] is None
    inferred = infer_printed_pages(rows + [{'pdf_page': 12, 'printed_page': '10'}])
    assert inferred[1]['printed_page'] == '9'
    conflicting = infer_printed_pages(inferred + [
        {'pdf_page': 11, 'printed_page': '5'}, {'pdf_page': 13, 'printed_page': None},
        {'pdf_page': 14, 'printed_page': '12'}])
    assert conflicting[1]['printed_page'] is None
    assert printed_page_map(conflicting) == {5: 11, 8: 10, 10: 12, 11: 13, 12: 14}


def test_local_offsets_allow_gaps_inside_sections_but_not_across_them():
    labels = {10: '8', 12: '10', 15: '11', 17: '13'}
    rows = infer_printed_pages([{'pdf_page': p, 'printed_page': labels.get(p)}
                               for p in range(9, 19)])
    assert {row['pdf_page']: row['printed_page'] for row in rows} == {
        9: None, 10: '8', 11: '9', 12: '10', 13: None, 14: None,
        15: '11', 16: '12', 17: '13', 18: None,
    }
