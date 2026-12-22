"""The scanned pages' article numbers against local OCR, after the reading (output/ocr_check.py)."""

from pathlib import Path

import pymupdf
import pytest

from cwc_catalogue.core.storage import dump, read
from cwc_catalogue.document import source
from cwc_catalogue.extraction.agent import CatalogueAgent
from cwc_catalogue.output import ocr_check
from helpers.pipeline import FakeBackend, pdf_file

SHAPES = {'99999', 'AA999'}

def reading(*articles, texts=(), views=()):
    nodes = [dict(article_id=a, kind='profile', label=a, bbox=[0.1, 0.1, 0.2, 0.2]) for a in articles]
    details = [dict(view_type='assembly_isometric', bbox=box) for box in views]
    return dict(
        unit=dict(pdf_page=1),
        source_text=[dict(text=t, bbox=[0, 0, 1, 1]) for t in texts],
        extraction=dict(nodes=nodes, tables=[], details=details),
    )

def lines(*texts):
    return [dict(text=t, bbox=[0.5, 0.5, 0.6, 0.6]) for t in texts]

def asked(readings, ocr, elsewhere='', **options):
    found = ocr_check.compare(readings, ocr, SHAPES, lambda box, article: article in elsewhere, **options)
    return [(f['kind'], f['article_id'], f['ocr_reads']) for f in found]

def test_two_readings_that_agree_ask_nothing():
    assert asked([reading('35413', 'AB 012')], lines('cleat 35413', 'AB012')) == []
    assert asked([reading('35413')], lines('Mullion'), elsewhere='35413') == []  # printed turned, along the profile

def test_a_number_ocr_does_not_find_is_asked_once_with_what_it_reads():
    assert asked([reading('35418')], lines('35413')) == [('not_confirmed', '35418', '35413')]
    assert asked([reading('35418')], lines('Mullion')) == [('not_confirmed', '35418', None)]

def test_a_number_nowhere_in_the_reading_may_be_a_missing_part():
    assert asked([reading('35413')], lines('35413', 'CD345')) == [('not_read', 'CD345', 'CD345')]
    assert asked([reading('35413', texts=['see CD345'])], lines('35413', 'CD345')) == []  # transcribed: seen
    assert asked([reading('35413')], lines('35413', '12.546', '1234567')) == []  # not how this catalogue prints one
    assert asked([reading('35413')], lines('35413', 'CD345'), complete=False) == []  # its region was not read
    assert asked([reading('35413', views=[[0.4, 0.4, 0.7, 0.7]])], lines('35413', 'CD345')) == []  # a 3D view

def scan(path):
    doc = pymupdf.open()
    doc.new_page().draw_rect((50, 50, 200, 200))
    doc.save(path)
    doc.close()
    return path

def run(tmp_path, pdf, **options):
    agent = CatalogueAgent(
        out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: FakeBackend([]), **options
    )
    return agent(pdf_url=pdf.as_uri())

def fake_ocr(monkeypatch, text):
    def pages(run, records, folder):
        for record in records:
            dump(run / folder / f"p{record['pdf_page']:04}.json", dict(text=text, lines=lines(text)))

    monkeypatch.setattr(source, 'ocr_engine', lambda: None)
    monkeypatch.setattr(source, 'ocr_pages', pages)
    monkeypatch.setattr(ocr_check, 'on_place', lambda *_: False)

def results(result):
    data = Path(result.output_directory) / 'data'
    checks = [q for q in read(data / 'questions.json') if q['category'] == 'scan_article_check']
    return checks, result.coverage.get('scans_checked_by_ocr')

def test_a_scan_is_checked_after_its_reading_and_only_asks(tmp_path, monkeypatch):
    fake_ocr(monkeypatch, 'A109 V100')  # the fixture reads A100 and V100
    pdf = scan(tmp_path / 'scan.pdf')
    result = run(tmp_path, pdf)
    checks, coverage = results(result)
    [question] = checks
    assert question['message'].startswith('A100: ') and question['message'].endswith('it reads A109')
    assert question['provenance']['pdf_page'] == 1 and coverage == dict(status='checked', pages=[1], unread_by_ocr=[])
    articles = read(Path(result.output_directory) / 'data' / 'article_db.json')['articles']
    assert 'A100' in {a['profile_id'] for a in articles}  # the value read is kept as it is

    replay = CatalogueAgent(out=tmp_path / 'replay', budget_usd=0, reuse=result.output_directory, replay=True)
    monkeypatch.setattr(source, 'ocr_engine', lambda: pytest.fail('a replay reads nothing again'))
    assert results(replay(pdf_url=pdf.as_uri())) == (checks, coverage)

def test_a_page_with_a_text_layer_needs_no_ocr(tmp_path, monkeypatch):
    monkeypatch.setattr(source, 'ocr_engine', lambda: pytest.fail('no page is scanned'))
    assert results(run(tmp_path, pdf_file(tmp_path / 'text.pdf'))) == ([], None)

def test_without_ocr_the_run_is_published_and_says_so(tmp_path, monkeypatch):
    def missing():
        raise RuntimeError('This needs the OCR extra')

    monkeypatch.setattr(source, 'ocr_engine', missing)
    checks, coverage = results(run(tmp_path, scan(tmp_path / 'scan.pdf')))
    assert checks == [] and coverage['status'].startswith('not checked: RuntimeError') and coverage['pages'] == [1]

def test_a_page_ocr_reads_no_number_on_is_listed_not_asked_about(tmp_path, monkeypatch):
    fake_ocr(monkeypatch, 'Mullion')
    checks, coverage = results(run(tmp_path, scan(tmp_path / 'scan.pdf')))
    assert checks == [] and coverage['unread_by_ocr'] == [1]

def test_a_number_printed_along_a_profile_is_read_on_its_own_place():
    class Engine:
        """Reads the number only when the place is taller than wide on the page and turned."""

        def __call__(self, png):
            image = pymupdf.Pixmap(png)
            turned = image.width > image.height
            box = type('B', (list,), {'tolist': lambda self: self})([[[0, 0]] * 4])
            return type('R', (), dict(txts=['17826' if turned else ''], boxes=box, scores=[1]))

    page = pymupdf.open().new_page()
    assert ocr_check.on_place(page, [0.4, 0.4, 0.42, 0.5], '17826', Engine())
    assert not ocr_check.on_place(page, [0.4, 0.4, 0.42, 0.5], '17827', Engine())
