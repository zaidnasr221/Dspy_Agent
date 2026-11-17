"""The local index reads reference, drawing and page-label patterns from knowledge/catalogue_conventions.json,
so another manufacturer's reference style is added as data, with no change to the Python code."""
import json
import shutil
from pathlib import Path

import pymupdf
import pytest

from facade_dspy.core.storage import read
from facade_dspy.knowledge import rules
from facade_dspy.pipeline.agent import FacadeExtractionAgent


def catalogue(path, body, footer):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 70), 'Demo manufacturer / Demo system / 2026')
    page.insert_text((50, 200), body)
    page.insert_text((50, page.rect.height - 15), footer)       # inside the footer band (bottom 6%)
    doc.save(path)
    doc.close()
    return path


def indexed(tmp_path, pdf):
    result = FacadeExtractionAgent(out=tmp_path / 'runs', index_only=True)(pdf_url=pdf.as_uri())
    return read(Path(result.output_directory) / 'index' / 'p0001.json')


def kinds(record):
    return {region['kind'] for region in record['region_candidates']}


def other_conventions(tmp_path, monkeypatch, **extra):
    """A copy of the knowledge folder whose catalogue conventions also know another manufacturer's style."""
    knowledge = tmp_path / 'knowledge'
    shutil.copytree(rules.KNOWLEDGE_DIR, knowledge)
    path = knowledge / 'catalogue_conventions.json'
    conventions = json.loads(path.read_text(encoding='utf-8'))
    for key, patterns in extra.items():
        conventions[key] = conventions[key] + patterns
    path.write_text(json.dumps(conventions), encoding='utf-8')
    monkeypatch.setattr(rules, 'KNOWLEDGE_DIR', knowledge)


OTHER_STYLE = dict(body='Section through mullion, see sheet DWG-120045', footer='P-12')


def test_current_conventions_find_drawings_and_printed_pages(tmp_path):
    record = indexed(tmp_path, catalogue(tmp_path / 'a.pdf', 'Section, see K1234567 and AB12345', 'D-7'))
    assert 'drawing_candidate' in kinds(record) and record['printed_page'] == 'D-7'
    assert {'K1234567', 'AB12345'} <= set(record['reference_candidates'])


def test_other_reference_style_is_not_known_by_default(tmp_path):
    record = indexed(tmp_path, catalogue(tmp_path / 'b.pdf', **OTHER_STYLE))
    assert 'drawing_candidate' not in kinds(record) and record['printed_page'] is None


def test_other_reference_style_is_added_as_data_only(tmp_path, monkeypatch):
    other_conventions(tmp_path, monkeypatch, drawing_reference_patterns=['DWG-\\d{6}'],
                      page_label_patterns=['\\bP-\\d+\\b'])
    record = indexed(tmp_path, catalogue(tmp_path / 'c.pdf', **OTHER_STYLE))
    assert 'drawing_candidate' in kinds(record)
    assert record['printed_page'] == 'P-12'
    assert 'DWG-120045' in record['reference_candidates']


def test_changed_conventions_refuse_a_stale_index(tmp_path, monkeypatch):
    pdf = catalogue(tmp_path / 'd.pdf', **OTHER_STYLE)
    indexed(tmp_path, pdf)
    other_conventions(tmp_path, monkeypatch, page_label_patterns=['\\bP-\\d+\\b'])
    with pytest.raises(ValueError, match='catalogue_conventions.json changed'):
        indexed(tmp_path, pdf)


def test_index_code_holds_no_reference_convention():
    source = (Path(rules.__file__).resolve().parents[1] / 'document' / 'source.py').read_text(encoding='utf-8')
    for pattern in json.loads((rules.KNOWLEDGE_DIR / 'catalogue_conventions.json').read_text(encoding='utf-8'))[
            'drawing_reference_patterns'] + ['D-\\d']:
        assert pattern not in source, pattern
