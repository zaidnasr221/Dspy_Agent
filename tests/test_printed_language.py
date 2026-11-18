"""Catalogues are read in English. A stray non-English printed word does not reject a page, but controlled
values and units must be English, and the shipped knowledge and prompts carry no other language."""

import re

import pytest

from facade_dspy.contracts.schema import prune, validate
from facade_dspy.knowledge import rules
from facade_dspy.knowledge.numbers import parse_length
from facade_dspy.pipeline import agent
from helpers.pipeline import page_result


def test_a_stray_non_english_printed_word_does_not_reject_the_page():
    page = page_result(3)
    page['nodes'][0]['label'] = 'Pfostenprofil für Glas'
    page['tables'][0]['rows'][0]['cells'] = ['A100', 'Größe 52']
    result = validate(page, 3)
    assert result['nodes'][0]['label'] == 'Pfostenprofil für Glas'


@pytest.mark.parametrize(
    'change,message',
    [
        (lambda p: p['measurements'][0].update(unit='мм'), 'unit must use the English vocabulary'),
        (lambda p: p.update(page_kind='détail'), 'page_kind must use the English vocabulary'),
        (lambda p: p['nodes'][0].update(kind='pièce'), 'node kind must use the English vocabulary'),
        (lambda p: p['relations'][0].update(predicate='befestigt_mit'), None),  # ASCII: not a language check
        (
            lambda p: p['measurements'][0].update(property='größe'),
            'measurement property must use the English vocabulary',
        ),
    ],
    ids=['unit', 'page-kind', 'node-kind', 'ascii-predicate', 'property'],
)
def test_controlled_values_and_units_are_english(change, message):
    page = page_result(3)
    change(page)
    if message is None:
        validate(page, 3)
        return
    with pytest.raises(ValueError, match=message):
        validate(page, 3)


def test_lengths_are_read_from_english_units_only():
    assert parse_length('150 mm')[0] == 150
    assert parse_length('15', 'cm')[0] == 150
    assert parse_length('2 m')[0] == 2000
    units = rules.knowledge('spacing_notation')['units']
    assert all(unit.isascii() for unit in units)


def test_shipped_knowledge_and_prompts_have_no_arabic():
    arabic = re.compile('[؀-ۿ]')
    for path in rules.KNOWLEDGE_DIR.glob('*.json'):
        assert not arabic.search(path.read_text(encoding='utf-8')), path.name
    for name in ('READING_RULES', 'REVIEW_RULES', 'RELATION_RULES', 'IDENTITY_RULES'):
        assert not arabic.search(getattr(agent, name)), name
        assert 'Arabic' not in getattr(agent, name), name


@pytest.mark.parametrize(
    'unit, quote, printed',
    [
        ('m', '150 mm', False),  # metre is not evidence inside millimetre
        ('m', '15 cm', False),
        ('m', 'length 3 m', True),
        ('mm', '150mm', True),
        ('mm', '150 mm.', True),
        ('m', '5 µm', False),  # a non-ASCII letter next to it is another unit (the old Latin-only check said True)
        ('m', '2 m²', False),  # m is not evidence for m² (another unit)
        ('m²', '2 m²', True),
    ],
)
def test_a_unit_is_printed_only_as_a_whole_symbol(unit, quote, printed):
    assert rules.printed_unit(unit, quote) is printed


def test_labels_are_compared_in_lower_case_with_single_spaces():
    assert rules.label_words('Corner  Mullion_profile') == 'corner mullion profile'
    assert rules.family({'label': 'corner mullion'}) == 'mullion'
    assert rules.family({'label': 'silicone'}) is None


@pytest.mark.parametrize('unit', ['45°', '°', 'mm²', 'cm³', 'cm⁴', 'µm', 'kg/m'])
def test_unit_symbols_are_english(unit):
    page = page_result(3)
    page['measurements'][0].update(unit=unit)
    assert validate(page, 3)['measurements'][0]['unit'] == unit


def test_a_non_english_unit_drops_only_its_measurement():
    page = page_result(3)
    page['measurements'].append(dict(page['measurements'][0], property='depth', unit='мм'))
    value, notes = prune(page)
    assert [m['property'] for m in value['measurements']] == ['width']
    assert any("unit 'мм' is not English" in note for note in notes)
    validate(value, 3)


def test_a_region_with_symbol_units_completes(tmp_path):
    """#201: a measurement printed as 45° (or cm³) no longer fails its region; the run completes and the
    measurement reaches the output with its unit."""
    from pathlib import Path

    from facade_dspy.core.storage import read
    from facade_dspy.pipeline.agent import FacadeExtractionAgent
    from helpers.pipeline import FakeBackend, pdf_file

    class SymbolUnits(FakeBackend):
        def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
            reply = super().execute(task, prompt, schema, folder, heartbeat)
            if task == 'extraction':
                measurements = reply['output']['extraction']['measurements']
                measurements.append(dict(measurements[0], property='angle', value=45, unit='°'))
                measurements.append(dict(measurements[0], property='volume', value=12, unit='cm³'))
            return reply

    result = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=1, backend_factory=lambda *_: SymbolUnits([]))(
        pdf_url=pdf_file(tmp_path / 'f.pdf').as_uri()
    )
    assert result.coverage['status'] == 'processing_finished_with_coverage_report'
    assert result.coverage['complete_proposal_pages'] == [1, 2] and result.coverage['missing_regions'] == []
    units = {
        (m['property'], m['unit']) for m in read(Path(result.output_directory) / 'data/internal/measurements.json')
    }
    assert {('angle', '°'), ('volume', 'cm³')} <= units
