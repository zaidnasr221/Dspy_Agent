"""Article numbers as printed: what is never one, and the article printed as an alternative."""

import pytest

from cwc_catalogue.postprocess import articles as article_index
from cwc_catalogue.postprocess import deliverables as D
from cwc_catalogue.knowledge import rules
from cwc_catalogue.output.article_table import build_article_table
from cwc_catalogue.output.published import lowercase, publish
from helpers.rows import article_row, detail_output, ref

def test_a_phone_number_a_standard_or_a_document_number_is_never_an_article():
    for label in ('Tel 966 3 8471300', 'Fax 8473010', 'P.O. Box 2080', 'DIN 9021', 'ISO 9001', 'Document 4567'):
        assert not rules.literal_article(label), label
    assert not rules.literal_article('Test report 210551')
    for label in ('EN015', 'TC5010', '50SG07', '235918'):  # article numbers stay article numbers
        assert rules.literal_article(label), label

def test_the_alternative_article_is_published_as_printed_and_a_note_in_lowercase():
    def fact(value):
        return dict(value=value, unit=None, evidence=ref(24, 'detail'))

    other = {'alternative': fact('50SG07'), 'note': fact('Only for coating'), 'system_variant': fact('System B')}
    table = detail_output(24, 'table', [article_row('o1', 'G1', other=other)])
    article_db, relation_db = D.build('C', [table])
    published, _, _ = publish(article_db, relation_db, build_article_table(article_db, []))
    published = lowercase(published)['articles'][0]['other']
    assert (published['alternative'], published['note'], published['system_variant']) == (
        '50SG07',
        'only for coating',
        'system b',
    )

def test_a_pack_column_is_a_packing_unit_and_a_plain_quantity_column_stays_a_quantity():
    from cwc_catalogue.postprocess.articles import field_name

    assert field_name('Qty/VE') == 'packing_unit' and field_name('VE') == 'packing_unit'
    assert field_name('Qty') == 'quantity' and field_name('Packing') != 'packing_unit'
    assert field_name('Pcs/VE') == 'packing_unit' and field_name('Weight/pack') != 'packing_unit'
    assert field_name('Bars/pack (6 m)') != 'packing_unit' and field_name('pack_size') != 'packing_unit'

def test_the_reader_is_offered_supports_but_not_its_inverse():
    from cwc_catalogue.knowledge import rules

    guide = rules.predicate_guide()
    assert '- supports:' in guide and 'supported_by' not in guide
    assert rules.canonical_predicate('supported_by') == 'supported_by'  # saved readings still read

def test_a_compact_number_ending_in_a_letter_is_an_article_number_and_a_force_is_not():
    from cwc_catalogue.document.source import article_mentions

    for number in ('12345678N', '1234567A', '12345B'):
        assert rules.literal_article(number) and rules.table_articles(number)[0] == [number], number
        assert set(rules.table_articles(f'{number} / 123456')[0]) == {number, '123456'}
        assert article_mentions(f'see {number} below') == {number}
    for value in ('1200N', '12000 N', '12000kN', '12345mm', '12345 kg'):
        assert not rules.literal_article(value), value

@pytest.mark.parametrize(
    'text',
    ['22x32', '150 x 1', '40X3', 'M8x85', 'M10 x 100', 'ST5.5x13', 'ST 4.8 x 19', '1785.6', '12345.6', '12,75'],
)
def test_a_size_a_screw_size_or_a_decimal_value_is_no_article_number(text):
    assert not rules.literal_article(text) and rules.table_articles(text)[0] == []

@pytest.mark.parametrize(
    'number',
    # a reinforcement profile named by its size keeps its letters and its number, a long number its two-digit variant
    [
        'S80X40X4',
        'SR40X40X2',
        '030.6400',
        '123456.10',
        '720-33-225-00',
        '08127000N',
        '50SG05',
        'K 40',
        'VE 116',
        '123456-14.5',
        'LA025*',
    ],
)
def test_an_article_number_with_a_size_dots_or_dashes_in_it_stays_one(number):
    assert rules.literal_article(number) and rules.table_articles(number)[0] == [number]

def test_two_whole_numbers_joined_by_a_slash_in_a_cell_are_two_articles():
    assert rules.table_articles('123456/123478')[0] == ['123456', '123478']
    assert rules.table_articles('123456/123478; 123490')[0] == ['123456', '123478', '123490']
    assert rules.table_articles('123456/478')[0] == ['123456/478']  # a shortened second number: as printed

@pytest.mark.parametrize(
    ('header', 'cells'),
    [
        ('Test report no.', ['3609/060/10', '3059/309/10']),
        ('Size', ['A2-70', 'A4-80']),
        ('Colour', ['RAL 9005', 'RAL 7016']),
        ('Hg', ['<= 10 000', '<= 20 000', '<= 30 000']),
    ],
)
def test_a_column_of_something_else_is_no_article_column_whatever_its_cells_look_like(header, cells):
    assert not article_index.article_column(header, [header], cells)

def test_a_column_of_article_numbers_is_found_under_any_other_header():
    for header in ('E1 gasket', 'Glass support', 'Fixing system', 'Standard profile', 'Size no.'):
        assert article_index.article_column(header, [header], ['123456', '123478', None])

def test_a_name_a_system_column_lists_is_no_article_in_the_other_tables():
    from cwc_catalogue.output.readings import system_names

    def row(header, cell):
        return dict(headers=[header, 'Depth'], cells=[cell, '50'])

    registry = {
        rules.article_key(text): [dict(kind=kind)]
        for text, kind in [('AB 50', 'table_reference'), ('AB 60', 'profile'), ('K 40', 'table_reference')]
    }
    system_names([row('System', 'AB 50'), row('System', 'AB 60'), row('Art. No.', 'K 40')], registry)
    assert sorted(registry) == ['AB 60', 'K 40']  # a part drawn with that number is an article all the same
