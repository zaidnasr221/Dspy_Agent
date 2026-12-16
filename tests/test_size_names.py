"""Sizes read under other names (review 2026-12-16): the part named in a size's name, and the names kept."""

from helpers.rows import article_row, detail_output, ref as _ref

def _size(value, page=22):
    return dict(value=value, unit='mm', evidence=_ref(page, 'table', str(value)))

def _publish(row):
    from cwc_catalogue.output.article_table import build_article_table
    from cwc_catalogue.output.published import publish
    from cwc_catalogue.postprocess import deliverables as D

    article_db, assembly_db = D.build('C', [detail_output(22, 'table', [row])])
    return publish(article_db, assembly_db, build_article_table(article_db, []))[0]['articles'][0]

def test_a_size_named_by_a_kind_of_part_is_the_articles_own_only_when_its_name_holds_it():
    from cwc_catalogue.postprocess.deliverables import other_name

    assert other_name('gasket_thickness', 'Inner glazing gasket') == 'size'  # the gasket's own: its constraint
    assert other_name('gasket_thickness', 'Glazing adaptor') == 'gasket_thickness'  # another part's: kept
    assert other_name('screw_size', None) == 'screw_size'
    assert other_name('section_height', 'Glazing adaptor') == 'printed_height'  # a whole-part word, as before

def test_sizes_under_different_names_keep_the_name_they_were_printed_with():
    article = _publish(article_row('o1', other={'thickness': _size(3.0), 'size': _size(8.0)}))
    assert article['constraint'] == '3 mm (thickness) | 8 mm'
    gasket = _publish(article_row('o1', role='Glazing adaptor', other={'gasket_thickness': _size(4.0)}))
    assert gasket['constraint'] is None and gasket['other']['gasket_thickness'] == '4 mm'
