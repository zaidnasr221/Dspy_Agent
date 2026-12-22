"""The columns of a printed table as the deliverables read them: their units, their names, their questions."""

from pathlib import Path

from cwc_catalogue.core.storage import read
from cwc_catalogue.extraction.agent import CatalogueAgent
from helpers.pipeline import FakeBackend, pdf_file

def _published(tmp_path, columns, units, rows, article='A100', nodes=()):
    """The run of a one-page catalogue printing one table: (its article, its questions)."""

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
                texts = [str(cell) for cells in rows for cell in cells if cell]
                reply['output']['source_text'] = [dict(text=text, bbox=box) for text in texts]
            return reply

    agent = CatalogueAgent(out=tmp_path / 'runs', budget_usd=9, backend_factory=lambda *_: PrintsTheTable([]))
    data = Path(agent(pdf_url=pdf_file(tmp_path / 'f.pdf', pages=1).as_uri()).output_directory) / 'data'
    articles = {a['profile_id']: a for a in read(data / 'article_db.json')['articles']}
    return articles.get(article), read(data / 'questions.json')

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
