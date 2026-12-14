from types import SimpleNamespace

from cwc_catalogue.pipeline.agent import FacadeExtractionAgent

def _choose(pages):
    units = [dict(unit_id=f"p{p['pdf_page']}", pdf_page=p['pdf_page'], parent=None, imported=False) for p in pages]
    agent = SimpleNamespace(units=units, target_pages=(), pilot_pages=())
    return FacadeExtractionAgent._extraction_order(agent, pages)[1]

def _page(number, text, tables=(), references=()):
    return dict(pdf_page=number, native_text=text, table_candidates=list(tables), reference_candidates=list(references))

def test_the_pilot_reads_the_richest_table_page_and_the_richest_drawing_page():
    pages = [
        _page(1, 'contents', tables=['t']),
        _page(2, 'x' * 3000, tables=['t']),
        _page(3, 'x' * 4000, tables=['t']),
        _page(4, 'drawing', references=['a', 'b']),
        _page(5, 'drawing', references=['a', 'b', 'c']),
    ]
    assert _choose(pages) == {'p3', 'p5'}

def test_a_catalogue_of_one_kind_gets_its_two_richest_pages():
    pages = [
        _page(1, 'd', references=['a']),
        _page(2, 'd', references=['a', 'b', 'c']),
        _page(3, 'd', references=['a', 'b']),
    ]
    assert _choose(pages) == {'p2', 'p3'}
