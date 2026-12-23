"""Pins the bugs found in the code review of 2026-12-22: values lost, given to another article or read wrong."""

import errno
from urllib.error import URLError

import pytest

from cwc_catalogue import cli
from cwc_catalogue.core.tool_protocol import ConnectionLost, NetworkFailure, NetworkGuard
from cwc_catalogue.extraction.agent import CatalogueAgent
from cwc_catalogue.knowledge import rules
from cwc_catalogue.knowledge.numbers import parse_length
from cwc_catalogue.output import article_table
from cwc_catalogue.output.readings import _own_columns
from cwc_catalogue.postprocess import articles
from helpers.pipeline import FakeBackend, pdf_file
from test_unexpected_errors import FailsOnPage

@pytest.mark.parametrize(
    'header',
    ['Colour code', 'RAL code', 'Article weight', 'Article depth', 'Article description', 'Profile notes']
    + ['Profile nominal depth', 'Part notes', 'Page ref', 'Ref. page', 'Reference line'],
)
def test_a_property_of_the_article_is_not_its_number(header):
    assert not rules.article_column(header)
    fields = [dict(header='Article No.', value='A1001'), dict(header=header, value='12')]
    assert [c['value'] for c in articles.property_cells(dict(literal_article_id='A1001', fields=fields))] == ['12']

@pytest.mark.parametrize(
    'header',
    ['Article', 'Article No.', 'Article No. / Description', 'Article code', 'Item code', 'Code', 'Codes', 'Part No.']
    + ['Part number', 'Item no', 'Profile No.', 'Profile #', 'Reference', 'Ref.', 'Art.-Nr.', 'Art. No'],
)
def test_a_number_column_stays_one(header):
    assert rules.article_column(header)

def test_two_long_hyphenated_ids_in_one_cell_are_both_read():
    assert rules.table_articles('123-45-678-01\n123-45-679-02') == (['123-45-678-01', '123-45-679-02'], [], '')
    assert rules.table_articles('123-45-678-01 + 123-45-679-02')[0] == ['123-45-678-01', '123-45-679-02']
    assert rules.table_articles('dated 2016-12-10')[0] == []

def test_an_article_of_a_table_in_blocks_side_by_side_has_its_own_block():
    columns = ['Article', 'Length', 'Article', 'Length']
    assert [_own_columns(columns, {'Article'}, i) for i in (0, 2)] == [(0, 2), (2, 4)]
    assert _own_columns(['Length', 'Article'] * 2, {'Article'}, 3) == (2, 4)  # the number last in its block
    for row in (['Article', 'Length', 'Article', 'Weight'], ['Article', 'Article'], ['Article', 'Length']):
        assert _own_columns(row, {'Article'}, 0) == (0, len(row))  # one row for all its articles

def test_a_side_by_side_table_gives_each_article_its_own_value():
    from cwc_catalogue.output.readings import Collected, _add_tables

    class Region:
        value = dict(
            tables=[
                dict(
                    id='t1',
                    title='t',
                    columns=['Article', 'Length', 'Article', 'Length'],
                    units=[None, 'mm', None, 'mm'],
                    footnotes=[],
                    bbox=[0, 0, 1, 1],
                    rows=[dict(cells=['A1001', '100', 'A2002', '200'], bbox=[0, 0, 1, 1])],
                )
            ]
        )
        record, index = {}, {}
        scoped = staticmethod(str)
        key = staticmethod(lambda *parts: ':'.join(map(str, parts)))
        provenance = staticmethod(lambda box: dict(pdf_page=1, bbox=box))

    found = Collected()
    _add_tables(Region, found)
    assert {key: rows[0]['cells'] for key, rows in found.registry.items()} == {
        'A1001': ['A1001', '100'],
        'A2002': ['A2002', '200'],
    }

def test_a_comma_after_a_leading_zero_is_a_decimal():
    assert parse_length('0,500', 'm') == (500.0, None) and parse_length('0,125', 'mm') == (0.125, None)
    assert parse_length('1,200', 'mm') == (1200.0, None) and parse_length('12,5', 'mm') == (12.5, None)

def test_the_article_table_puts_a_profile_sheet_before_a_drawing():
    def row(detail, spacing):
        return dict(
            article_table._empty_row(dict(profile_id='A1', profile_role=None), 'top'), detail_id=detail, spacing=spacing
        )

    rows = [row('d1', 300.0), row('d2', 400.0)]
    places = [dict(detail_id=f'd{n}', page=n, view_type='assembly_section_2d', profile_sheet=n == 1) for n in (1, 2)]
    article_table._source_order(dict(occurrences=places), rows)
    assert [r['spacing'] for r in rows] == [300.0, None]

def test_a_merged_occurrence_keeps_that_it_is_on_a_profile_sheet():
    from cwc_catalogue.postprocess.merge import _merge
    from test_profile_sheets import output, row

    merged = _merge([(row('Gasket X1'), dict(output('assembly_section_2d', 2), profile_sheet=True))])
    assert [o['profile_sheet'] for o in merged['occurrences']] == [True]

def test_a_weight_per_metre_read_on_a_drawing_is_linked_to_the_article_elsewhere():
    names = articles.PORTABLE_MEASUREMENTS
    assert {
        name for name in names if articles.field_name(name) != name
    } == set()  # a name no reading gets links nothing
    for printed in ('weight per metre', 'mass_per_metre', 'mass per length'):
        assert articles.field_name(printed) in names

@pytest.mark.parametrize('workers', [1, 3])
def test_a_lost_connection_stops_the_run_and_the_next_run_goes_on(tmp_path, workers):
    pdf = pdf_file(tmp_path / 'fixture.pdf')

    def run(backend):
        agent = CatalogueAgent(
            out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda r, b: backend, workers=workers
        )
        return agent(pdf_url=pdf.as_uri())

    with pytest.raises(ConnectionLost):
        run(FailsOnPage([], 2, URLError(OSError(errno.ENETUNREACH, 'Network is unreachable'))))
    result = run(FakeBackend([]))  # no --retry-failed
    assert result.coverage['missing_regions'] == [] and result.coverage['remaining_pages'] == []

@pytest.mark.parametrize(
    'error,lost',
    [
        (URLError(__import__('socket').gaierror(-2, 'Name or service not known')), True),
        (URLError(ConnectionRefusedError(111, 'refused')), True),
        (TimeoutError('The read operation timed out'), False),  # one slow call: only its region is left
        (ConnectionResetError(104, 'reset'), False),
    ],
)
def test_only_a_connection_that_is_gone_stops_every_call(error, lost):
    class Backend:
        def execute(self):
            raise error

    with pytest.raises(NetworkFailure) as raised:
        NetworkGuard(Backend()).execute()
    assert isinstance(raised.value, ConnectionLost) is lost

def test_an_existing_export_zip_is_refused_before_the_run(tmp_path, monkeypatch, capsys):
    taken = tmp_path / 'results.zip'
    taken.write_bytes(b'')
    monkeypatch.setattr(cli, 'CatalogueAgent', lambda **_: pytest.fail('the run started'))
    with pytest.raises(SystemExit):
        cli.main(['x.pdf', '--export-zip', str(taken)])
    assert 'choose a new results ZIP path' in capsys.readouterr().err
