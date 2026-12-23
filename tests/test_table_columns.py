"""The columns of a printed table as the deliverables read them: their units, their names, their questions."""

from pathlib import Path

from cwc_catalogue.core.storage import read
from cwc_catalogue.extraction.agent import CatalogueAgent
from helpers.pipeline import FakeBackend, pdf_file

def _published(tmp_path, columns, units, rows, article='A100', nodes=(), printed=()):
    """The run of a one-page catalogue printing one table: (its article, its questions)."""
    articles, questions = _run(tmp_path, columns, units, rows, nodes, printed)
    return articles.get(article), questions

def _run(tmp_path, columns, units, rows, nodes=(), printed=(), part_columns=None):
    """The same: ({article number: article}, questions); printed: what the page prints beside the cells."""

    class PrintsTheTable(FakeBackend):
        def execute(self, task, prompt, schema, folder):
            reply = super().execute(task, prompt, schema, folder)
            if task == 'extraction':
                page = reply['output']['extraction']
                box = page['tables'][0]['bbox']
                page.update(
                    measurements=[], relations=[], unresolved=[], nodes=[dict(page['nodes'][0], **n) for n in nodes]
                )
                page['tables'][0].update(
                    columns=columns, units=units, rows=[dict(cells=cells, bbox=box) for cells in rows], footnotes=[]
                )
                if part_columns is not None:  # a reading made before it was asked holds none
                    page['tables'][0]['part_columns'] = part_columns
                texts = [*printed, *(str(cell) for cells in rows for cell in cells if cell)]
                reply['output']['source_text'] = [dict(text=text, bbox=box) for text in texts]
            return reply

    agent = CatalogueAgent(out=tmp_path / 'runs', budget_usd=9, backend_factory=lambda *_: PrintsTheTable([]))
    data = Path(agent(pdf_url=pdf_file(tmp_path / 'f.pdf', pages=1).as_uri()).output_directory) / 'data'
    return {a['profile_id']: a for a in read(data / 'article_db.json')['articles']}, read(data / 'questions.json')

def test_a_unit_printed_in_brackets_is_that_unit(tmp_path):
    columns, units = ['Article', 'Thickness', 'Travel', 'Load'], [None, '(mm)', 'mm (as printed in header)', '[kN]']
    article, _ = _published(tmp_path, columns, units, [['A100', '5', '30', '2']])
    assert article['constraint'] == 5
    assert (article['other']['travel'], article['other']['load']) == ('30 mm', '2 kn')

def test_two_columns_told_apart_by_letter_case_only_are_two_values_named_with_their_unit(tmp_path):
    columns, units = ['Article', 'A', 'a', 'Load'], [None, '(cm\u00b2)', 'cm', 'kN']  # a length is published in mm
    article, questions = _published(tmp_path, columns, units, [['A100', '4.08', '5.5', '2']])
    assert article['other'] == {'a_cm2': '4.08 cm\u00b2', 'a_mm': '55 mm', 'load': '2 kn'}
    assert not [q for q in questions if q['category'] == 'conflict']

def test_a_cell_printing_nothing_is_no_side_of_a_question(tmp_path):
    article, questions = _published(
        tmp_path, ['Article', 'Load'], [None, 'kN'], [['A100', '----'], ['A100', '2'], ['A200', '3']]
    )
    assert article['other'] == {'load': '2 kn'} and not [q for q in questions if q['category'] == 'conflict']

def test_a_number_that_is_no_article_number_is_asked_about_once(tmp_path):
    _, questions = _published(
        tmp_path, ['Article', 'Load'], [None, 'kN'], [['A100', '2'], ['87*', '3']], nodes=[dict(article_id='87*')]
    )
    asked = [
        q['category'] for q in questions if q['category'] in ('unresolved_article_label', 'unparsed_table_article_cell')
    ]
    assert asked == ['unresolved_article_label']

def _names(tmp_path, columns, rows, printed=None, part_columns=None):
    """{article number: its printed role} of a one-page catalogue printing one table."""
    texts = columns if printed is None else printed
    articles, _ = _run(tmp_path, columns, [None] * len(columns), rows, printed=texts, part_columns=part_columns)
    return {number: article['printed_role'] for number, article in articles.items()}

def test_a_column_named_by_a_kind_of_part_gives_its_articles_that_name(tmp_path):
    rows = [['28', 'A101', 'B201'], ['30', 'A102', 'B201']]
    assert _names(tmp_path, ['Infill mm', 'Inner gasket', 'Glass holder'], rows) == {
        'A101': 'inner gasket',
        'A102': 'inner gasket',
        'B201': 'glass holder',
    }

def test_a_column_named_by_a_system_or_a_group_names_no_part(tmp_path):
    rows = [['A101', 'B201'], ['A102', 'B202']]
    assert set(_names(tmp_path, ['AB 50 (60)', 'SECTIONS'], rows).values()) == {None}

def test_a_column_name_the_page_does_not_print_is_the_readers_own_and_names_no_part(tmp_path):
    rows = [['A101', 'B201'], ['A102', 'B202']]  # a column headed by a pictogram alone
    assert set(_names(tmp_path, ['Clip (pictogram)', 'Spacer'], rows, printed=['Al']).values()) == {None}

def test_the_name_its_row_prints_comes_before_the_columns(tmp_path):
    rows = [['A101', 'Corner clip long'], ['A102', None]]
    assert _names(tmp_path, ['Clip', 'Description'], rows) == {'A101': 'corner clip long', 'A102': 'clip'}

# The reader says which columns name their parts (part_columns); the words of field_names.json are for older readings.

def test_the_columns_the_reader_marks_name_their_parts_whatever_the_name(tmp_path):
    rows = [['A101', 'B201', 'C301'], ['A102', 'B202', 'C302']]
    names = _names(
        tmp_path, ['Reducer', 'Glass Configuration', 'Louvre blade'], rows, part_columns=['Reducer', 'Louvre blade']
    )
    assert {n: names[n] for n in ('A101', 'A102', 'B201', 'C302')} == {
        'A101': 'reducer',
        'A102': 'reducer',
        'B201': None,
        'C302': 'louvre blade',
    }

def test_a_column_the_reader_does_not_mark_names_no_part_even_with_a_known_word(tmp_path):
    rows = [['A101', 'B201'], ['A102', 'B202']]
    assert set(_names(tmp_path, ['Gasket series', 'Item'], rows, part_columns=[]).values()) == {None}

def test_a_marked_column_still_has_to_be_printed_on_the_page(tmp_path):
    rows = [['A101', 'B201'], ['A102', 'B202']]
    names = _names(
        tmp_path,
        ['Clip', 'Thermal break / Reducer'],
        rows,
        ['Al', 'Thermal break', 'Reducer'],
        ['Clip', 'Thermal break / Reducer'],
    )
    assert names == {'A101': None, 'A102': None, 'B201': 'reducer', 'B202': 'reducer'}  # a merged header: its own part

def test_the_one_number_of_a_marked_column_is_an_article(tmp_path):
    assert _names(tmp_path, ['Infill mm', 'Reducer'], [['28', 'A101']], part_columns=['Reducer']) == {'A101': 'reducer'}

def test_the_reader_is_always_asked_and_a_saved_reading_without_the_answer_still_reads():
    from cwc_catalogue.contracts.schema import Table

    schema = Table.model_json_schema()
    assert 'part_columns' in schema['required'] and schema['properties']['part_columns']['type'] == 'array'
    saved = dict(id='t', title='', columns=['Item'], units=[None], rows=[], footnotes=[], bbox=[0, 0, 1, 1])
    assert Table.model_validate(saved).part_columns is None
