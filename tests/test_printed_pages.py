from cwc_catalogue.core.page_numbers import infer_printed_pages, margin_page_number
from cwc_catalogue.document.source import enrich_printed_page_index
from cwc_catalogue.core.storage import dump

def test_read_standalone_margin_labels_from_native_and_search_ocr(tmp_path):
    lines = [{'text': '17', 'bbox': [0, 0.95, 0.1, 0.97]}, {'text': '999', 'bbox': [0, 0.3, 0.1, 0.4]}]
    assert margin_page_number(lines) == '17'
    assert margin_page_number([{'text': '3', 'bbox': [0, 0.01, 0.1, 0.03]}]) == '3'
    label = [{'text': '18', 'bbox': [0, 0.95, 0.1, 0.97]}]
    dump(tmp_path / 'search_ocr_v1/p0020.json', {'method': 'ocr', 'lines': label})
    index = enrich_printed_page_index(
        tmp_path,
        [
            {'pdf_page': 19, 'printed_page': None, 'native_lines': lines},
            {'pdf_page': 20, 'printed_page': None},
            {'pdf_page': 21, 'printed_page': None},
            {'pdf_page': 22, 'printed_page': '20'},
        ],
    )
    assert [row.get('printed_page_source') for row in index] == ['native', 'ocr', 'inferred', None]

def test_inference_requires_two_agreeing_reads_and_retracts_if_offsets_conflict():
    rows = [{'pdf_page': 10, 'printed_page': '8'}, {'pdf_page': 11, 'printed_page': None}]
    assert infer_printed_pages(rows)[1]['printed_page'] is None
    inferred = infer_printed_pages(rows + [{'pdf_page': 12, 'printed_page': '10'}])
    assert inferred[1]['printed_page'] == '9'
    conflicting = infer_printed_pages(
        rows + [{'pdf_page': 12, 'printed_page': '9'}, {'pdf_page': 14, 'printed_page': '11'}]
    )
    assert conflicting[1]['printed_page'] is None

def test_local_offsets_allow_gaps_inside_sections_but_not_across_them():
    labels = {10: '8', 12: '10', 15: '11', 17: '13'}
    rows = infer_printed_pages([{'pdf_page': p, 'printed_page': labels.get(p)} for p in range(9, 19)])
    assert {row['pdf_page']: row['printed_page'] for row in rows} == {
        9: None,
        10: '8',
        11: '9',
        12: '10',
        13: None,
        14: None,
        15: '11',
        16: '12',
        17: '13',
        18: None,
    }

def test_margin_year_and_isolated_out_of_order_read_are_rejected():
    labels = {10: '8', 11: '2021', 12: '10', 13: '99', 14: '12'}
    rows = infer_printed_pages([dict(pdf_page=p, printed_page=label) for p, label in labels.items()])
    assert [r['printed_page'] for r in rows] == ['8', '9', '10', '11', '12']
    assert rows[1]['printed_page_source'] == rows[3]['printed_page_source'] == 'inferred'

def test_repeated_printed_pages_resolve_only_in_the_referring_section():
    from cwc_catalogue.document.references import find

    index = [dict(pdf_page=p, printed_page=n) for p, n in [(10, 1), (11, 2), (20, 1), (21, 2)]]
    facts = [dict(evidence='See page 1', provenance={'pdf_page': p}) for p in (11, 21, 15)]
    links = find([], [], [], [], [], facts, index)
    assert [link['target_pages'] for link in links] == [[10], [20], []]

def test_section_and_lettered_page_labels_are_read_and_matched_as_printed():
    from cwc_catalogue.document.references import find

    assert margin_page_number([{'text': '44.1', 'bbox': [0, 0.95, 0.1, 0.97]}]) == '44.1'
    assert margin_page_number([{'text': 'D-15', 'bbox': [0, 0.95, 0.1, 0.97]}]) == 'D-15'
    assert margin_page_number([{'text': '11.2018', 'bbox': [0, 0.95, 0.1, 0.97]}]) is None  # a date, no page
    index = [dict(pdf_page=p, printed_page=n) for p, n in [(50, '44'), (51, '44.1'), (52, 'D-15')]]
    facts = [dict(evidence=text, provenance={'pdf_page': 60}) for text in ('See page 44.1', 'see page D-15')]
    assert [link['target_pages'] for link in find([], [], [], [], [], facts, index)] == [[51], [52]]

def test_a_date_or_version_in_the_margin_never_hides_or_replaces_a_page_number():
    def margin(*texts):
        return [{'text': text, 'bbox': [0, 0.95, 0.1, 0.97]} for text in texts]

    assert margin_page_number(margin('45', '03.24')) == '45' and margin_page_number(margin('45', 'A-1')) == '45'
    index = [dict(pdf_page=p, printed_page=n) for p, n in [(10, '8'), (11, '9'), (12, '2.0'), (13, '11')]]
    assert [row['printed_page'] for row in infer_printed_pages(index)] == ['8', '9', '10', '11']
    index = [dict(pdf_page=p, printed_page=n) for p, n in [(50, '44'), (51, '44.1'), (52, '45')]]
    assert [row['printed_page'] for row in infer_printed_pages(index)] == ['44', '44.1', '45']

def test_the_page_label_is_read_again_from_saved_ocr_lines(tmp_path):
    lines = [{'text': '45', 'bbox': [0, 0.95, 0.1, 0.97]}, {'text': '03.24', 'bbox': [0.8, 0.95, 0.9, 0.97]}]
    dump(tmp_path / 'search_ocr_v1/p0001.json', {'method': 'ocr', 'lines': lines})
    assert enrich_printed_page_index(tmp_path, [{'pdf_page': 1, 'printed_page': None}])[0]['printed_page'] == '45'
