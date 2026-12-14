"""Article numbers as printed: what is never one, and the article printed as an alternative."""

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
    article_db, assembly_db = D.build('C', [table])
    published, _, _ = publish(article_db, assembly_db, build_article_table(article_db, []))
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
