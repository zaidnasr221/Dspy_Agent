"""The PDF text layer given to the reader: the region's lines with their boxes."""

def test_the_reader_gets_the_region_s_text_lines_with_their_boxes():
    from cwc_catalogue.document.source import region_text

    record = dict(
        native_lines=[
            dict(text='A100 cover cap', bbox=[0.10, 0.20, 0.30, 0.22]),
            dict(text='B200', bbox=[0.70, 0.80, 0.75, 0.82]),
        ]
    )
    assert region_text(record, [0, 0, 0.5, 0.5]) == '[0.100, 0.200, 0.300, 0.220] A100 cover cap\n'
    assert region_text(dict(native_lines=[]), [0, 0, 1, 1]) == ''  # a scanned page: nothing

def mixed_pdf(path):
    """A text page; an image page with nothing, one with a page number, and one that is a text page's background."""
    import pymupdf

    picture = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 60, 80), False)
    picture.clear_with(200)
    line = 'A100 connector 52 mm; V100 screw, material unknown, printed in the page text'
    doc = pymupdf.open()
    for image, lines in ((False, 4), (True, 0), (True, 1), (True, 4)):
        page = doc.new_page()
        if image:
            page.insert_image(page.rect, pixmap=picture, keep_proportion=False)
        for n in range(lines):
            page.insert_text((50, 70 + 20 * n), line if lines > 1 else 'Demo manufacturer catalogue, sheet 3')
    doc.save(path)
    doc.close()
    return path

def test_only_a_scanned_page_is_sent_the_scan_rules_and_no_empty_text_file(tmp_path):
    from cwc_catalogue.contracts.prompts import SCAN_RULES
    from cwc_catalogue.core.storage import read
    from cwc_catalogue.extraction.agent import CatalogueAgent
    from helpers.pipeline import FakeBackend

    sent = {}

    class Recorder(FakeBackend):
        def execute(self, task, prompt, schema, folder):
            if task == 'extraction':
                text = folder / 'native.txt'
                sent[read(folder / 'scope.json')['pdf_page']] = (
                    SCAN_RULES in prompt,
                    text.read_text(encoding='utf-8') if text.exists() else None,
                )
            return super().execute(task, prompt, schema, folder)

    pdf = mixed_pdf(tmp_path / 'mixed.pdf')
    CatalogueAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: Recorder([]))(
        pdf_url=pdf.as_uri()
    )
    assert {page: scan for page, (scan, _) in sent.items()} == {1: False, 2: True, 3: True, 4: False}
    assert sent[2][1] is None  # no empty file
    assert 'sheet 3' in sent[3][1] and 'A100' in sent[1][1] and 'A100' in sent[4][1]  # a printed text is always sent

def test_the_scan_rules_are_part_of_the_reading_contract(tmp_path):
    from cwc_catalogue.contracts.prompts import PIECE_LAYOUT_RULES, READING_RULES, SCAN_RULES
    from cwc_catalogue.core.reading_contract import text_hash
    from cwc_catalogue.core.storage import read
    from cwc_catalogue.extraction.agent import CatalogueAgent
    from helpers.pipeline import FakeBackend, pdf_file

    result = CatalogueAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: FakeBackend([]))(
        pdf_url=pdf_file(tmp_path / 'x.pdf').as_uri()
    )
    from pathlib import Path

    saved = read(Path(result.output_directory) / 'contracts' / 'region_extraction.json')
    assert text_hash(READING_RULES + SCAN_RULES + PIECE_LAYOUT_RULES) in saved.values()
