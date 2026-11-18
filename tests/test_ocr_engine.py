"""Local search OCR uses rapidocr 3 (rapidocr-onnxruntime stops at Python 3.12; this project runs on 3.14)."""

import importlib.util

import numpy
import pymupdf
import pytest

from facade_dspy.document import source


class Output:
    """The shape rapidocr 3 returns: parallel boxes (n x 4 x 2), texts and scores."""

    def __init__(self, boxes, txts, scores):
        self.boxes, self.txts, self.scores = boxes, txts, scores


def test_ocr_rows_turn_rapidocr_output_into_box_text_confidence_rows():
    box = [[10, 20], [90, 20], [90, 40], [10, 40]]
    rows = source.ocr_rows(lambda png: Output(numpy.array([box]), ('A100 connector',), (0.97,)), b'png')
    assert rows == [(box, 'A100 connector', 0.97)]
    assert source.ocr_rows(lambda png: Output(None, None, None), b'png') == []


def test_ocr_cache_key_names_the_engine():
    assert source._ocr_settings().startswith('rapidocr-')


@pytest.mark.skipif(importlib.util.find_spec('rapidocr') is None, reason='needs the ocr extra')
def test_the_ocr_extra_reads_a_scanned_page(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 120), 'Mullion A100 connector 52 mm', fontsize=22)
    scan = pymupdf.open()
    scan.new_page().insert_image(page.rect, stream=page.get_pixmap(dpi=150).tobytes('png'))  # image only, no text layer
    scan.save(tmp_path / 'scan.pdf')
    result = source._ocr_page(tmp_path / 'scan.pdf', 1)
    assert result['method'] == 'ocr' and 'A100' in result['text']
