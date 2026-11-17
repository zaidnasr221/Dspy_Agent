"""Arabic catalogues: printed text may be Arabic; field names and controlled values stay English."""
import copy

import pytest

from facade_dspy.contracts.schema import validate
from facade_dspy.knowledge import rules
from helpers.pipeline import page_result


def arabic_page():
    page = page_result(3)
    page['details'][0]['title'] = 'قطاع أفقي في العارضة'
    connector, screw = page['nodes']
    connector.update(label='القائم الرأسي', profile_role='mullion')
    screw.update(label='مسمار ذاتي القلاووظ')
    page['relations'][0]['evidence'] = 'سهم من رقم ٢ إلى المسمار'
    page['tables'][0].update(title='جدول القطاعات', columns=['رقم القطاع', 'الوصف'])
    page['tables'][0]['rows'][0]['cells'] = ['A100', 'قائم ألومنيوم']
    page['unresolved'] = ['الخامة غير مذكورة']
    return page


def test_arabic_printed_text_is_accepted():
    result = validate(arabic_page(), 3)
    assert result['nodes'][0]['label'] == 'القائم الرأسي'
    assert result['tables'][0]['rows'][0]['cells'][1] == 'قائم ألومنيوم'


def test_controlled_values_stay_english():
    page = arabic_page()
    page['nodes'][0]['profile_role'] = 'قائم'
    with pytest.raises(ValueError):
        validate(page, 3)
    for change in (lambda page: page.update(page_kind='تفصيلة'),
                   lambda page: page['nodes'][0].update(kind='قطاع'),
                   lambda page: page['relations'][0].update(predicate='مثبت بـ'),
                   lambda page: page['measurements'][0].update(property='عرض')):
        page = arabic_page()
        change(page)
        with pytest.raises(ValueError, match='English vocabulary'):
            validate(page, 3)


def test_prompt_keeps_printed_text_and_english_vocabulary():
    from facade_dspy.pipeline.agent import READING_RULES
    assert 'Printed text keeps the source language' in READING_RULES
    assert 'Controlled values are always the English values' in READING_RULES
    assert 'evidence quotes and units are copied as printed' in READING_RULES


def test_arabic_units_are_accepted_and_read():
    from facade_dspy.knowledge.numbers import parse_length
    page = arabic_page()
    page['measurements'][0].update(unit='مم')
    assert validate(page, 3)['measurements'][0]['unit'] == 'مم'
    assert parse_length('150 مم')[0] == 150
    assert parse_length('15', 'سم')[0] == 150
    assert parse_length('2 متر')[0] == 2000
    assert parse_length('150 mm')[0] == 150


@pytest.mark.parametrize('label, role', [
    ('القائم', 'mullion'),
    ('قائم رأسى', 'mullion'),            # final ya written as alef maqsura
    ('العارضة الأفقية', 'transom'),
    ('شريحة الضغط', 'pressure_plate'),
    ('جوان خارجي', 'gasket_external'),
    ('السيليكون الإنشائي', 'structural_silicone'),
    ('سيليكون انشائي', 'structural_silicone'),  # hamza dropped
    ('حامل الزجاج', 'glass_support'),     # longer synonym beats 'زجاج'
    ('الزجاج', 'glass'),
    ('مسمار برشام', 'rivet'),
    ('قاعدة زجاج', 'setting_block'),
])
def test_arabic_label_gets_its_role(label, role):
    assert rules.family({'label': label}) == role


def test_arabic_ambiguous_label_decides_nothing():
    assert rules.family({'label': 'ماسك الزجاج'}) is None


def test_english_labels_unchanged():
    assert rules.label_words('Corner  Mullion_profile') == 'corner mullion profile'
    assert rules.family({'label': 'corner mullion'}) == 'mullion'
    assert rules.family({'label': 'silicone'}) is None
