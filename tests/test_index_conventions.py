"""The local index reads reference, drawing and page-label patterns from knowledge/catalogue_conventions.json,
so another manufacturer's reference style is added as data, with no change to the Python code."""

import json
import re
import shutil
from pathlib import Path

import pymupdf
import pytest

from facade_dspy.core.storage import dump, read
from facade_dspy.document.source import index_conventions, matches
from facade_dspy.knowledge import rules
from facade_dspy.pipeline.agent import FacadeExtractionAgent


def catalogue(path, body, footer):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 70), 'Demo manufacturer / Demo system / 2026')
    page.insert_text((50, 200), body)
    page.insert_text((50, page.rect.height - 15), footer)  # inside the footer band (bottom 6%)
    doc.save(path)
    doc.close()
    return path


def indexed(tmp_path, pdf):
    result = FacadeExtractionAgent(out=tmp_path / 'runs', index_only=True)(pdf_url=pdf.as_uri())
    return read(Path(result.output_directory) / 'index' / 'p0001.json')


def kinds(record):
    return {region['kind'] for region in record['region_candidates']}


def other_conventions(tmp_path, monkeypatch, notes=None, **extra):
    """A copy of the knowledge folder whose catalogue conventions also know another manufacturer's style
    (pattern lists in extra are appended) or carry other notes (notes replace '_' keys)."""
    knowledge = tmp_path / 'knowledge'
    shutil.rmtree(knowledge, ignore_errors=True)
    shutil.copytree(rules.KNOWLEDGE_DIR, knowledge)
    path = knowledge / 'catalogue_conventions.json'
    conventions = json.loads(path.read_text(encoding='utf-8'))
    for key, patterns in extra.items():
        conventions[key] = conventions[key] + patterns
    conventions.update(notes or {})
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
    other_conventions(
        tmp_path,
        monkeypatch,
        index_drawing_reference_patterns=['DWG-\\d{6}'],
        drawing_candidate_prefixes=['DWG-'],
        page_label_patterns=['\\bP-\\d+\\b'],
    )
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
    conventions = json.loads((rules.KNOWLEDGE_DIR / 'catalogue_conventions.json').read_text(encoding='utf-8'))
    for pattern in (
        conventions['index_drawing_reference_patterns'] + conventions['drawing_candidate_prefixes'] + ['D-\\d', 'geff']
    ):
        assert pattern not in source, pattern


# The index before the patterns moved to knowledge/ (source.py before 173a35b), kept here as the reference.
OLD_REFERENCE = re.compile(r'\b(?:geff[fpc]\d+|K\d{7}|[A-Z]{1,4}\d{3,8}|\d{3}[ \u00a0]?\d{3})\b')


def old_index(text):
    refs = sorted(set(OLD_REFERENCE.findall(text)))
    return refs, any(re.match(r'K\d{7}|geff', r, re.I) for r in refs)


@pytest.mark.parametrize(
    'text',
    [
        'see geff',
        'see geffp',
        'see geff123',
        'see geffp12',
        'see geffc7 and geffx',
        'see K1234567',
        'see K12345678',
        'see GEFF123',
        'see AB12345',
        '123 456 only',
        'no reference here',
    ],
)
def test_index_finds_what_the_old_code_found(text):
    reference, drawing, _, _ = index_conventions()
    refs = sorted(set(matches(reference, text)))
    assert (refs, any(drawing.match(r) for r in refs)) == old_index(text)


def test_editing_a_note_keeps_an_existing_index(tmp_path, monkeypatch):
    pdf = catalogue(tmp_path / 'e.pdf', 'Section, see K1234567', 'D-7')
    first = indexed(tmp_path, pdf)
    other_conventions(tmp_path, monkeypatch, notes={'_doc': 'reworded note', '_page_label_patterns': 'other words'})
    assert indexed(tmp_path, pdf) == first


def test_patterns_with_groups_keep_the_whole_reference(tmp_path, monkeypatch):
    other_conventions(
        tmp_path,
        monkeypatch,
        index_drawing_reference_patterns=['DWG-(\\d{6})'],
        drawing_candidate_prefixes=['(DWG)-'],
        page_label_patterns=['\\bP-(\\d+)\\b'],
    )
    record = indexed(tmp_path, catalogue(tmp_path / 'f.pdf', **OTHER_STYLE))
    assert record['printed_page'] == 'P-12'
    assert 'DWG-120045' in record['reference_candidates'] and '120045' not in record['reference_candidates']
    assert 'drawing_candidate' in kinds(record)


def test_index_from_the_whole_file_hash_is_refused(tmp_path):
    """An index written by 173a35b (whole-file hash, broader drawing patterns) is not reused."""
    pdf = catalogue(tmp_path / 'g.pdf', 'Section, see K1234567', 'D-7')
    indexed(tmp_path, pdf)
    path = next((tmp_path / 'runs').glob('*/index/p0001.json'))
    record = read(path)
    record['conventions_sha256'] = record.pop('index_patterns_sha256')
    dump(path, record)
    for state in path.parents[1].rglob('queue.sqlite*'):  # as if the index had been written by that commit
        state.unlink()
    with pytest.raises(ValueError, match='earlier catalogue_conventions.json patterns'):
        indexed(tmp_path, pdf)
