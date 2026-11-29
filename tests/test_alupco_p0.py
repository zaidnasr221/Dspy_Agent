"""P0 regressions from the ALUPCO 50 SG catalogue (data/50SG ALUPCO PDF COMBINED.pdf).

Values are transcribed from physical page 15 ("Rubber gaskets & isolators" table and the
transom section callouts) and page 13 (installation positions 1-7). The pages have no
embedded text, so the strings below are what a visual reader returns. Offline only.
"""

from pathlib import Path
import pytest

from facade_dspy.knowledge import rules
from facade_dspy.output.relationship_status import relationship_status
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.core.storage import read
from helpers.pipeline import FakeBackend, pdf_file

ALUPCO = dict(
    manufacturer_brand='ALUPCO',
    legal_manufacturer=None,
    system_id='50 SG',
    document_name='4-Sided Structural Glazing 50 SG',
    edition=None,
    copyright_notice=None,
    evidence_pages=[1],
    unresolved=[],
)


@pytest.fixture
def alupco():
    return None  # one generic rule set; kept as a fixture so test signatures stay readable


# --- 1. Table article ID tokenization -------------------------------------------------


@pytest.mark.parametrize(
    'cell,expected',
    [
        ('Art.-Nr. 235 918-11.5 (Isolator 11.4mm)', ['235 918-11.5']),
        ('Art.-Nr. 235 918-14.5 (Isolator 14.5mm)', ['235 918-14.5']),
        ('Art.-Nr. 235 918-18.5 (Isolator 18.5mm)', ['235 918-18.5']),
        ('Art.-Nr. 235 918-20.5 (Isolator 20.5mm)', ['235 918-20.5']),
        ('Art.-Nr. 235 545', ['235 545']),
        ('Art.-Nr. 235 546', ['235 546']),
        ('Art.-Nr. 235 547', ['235 547']),
        ('Art.-Nr. 237 351', ['237 351']),
        ('235918 (20.5mm)', ['235918']),
        ('235456', ['235456']),
        ('32476', ['32476']),
        ('32478', ['32478']),
        ('32477', ['32477']),
        ('235917', ['235917']),
    ],
)
def test_page15_article_cells_keep_complete_ids(cell, expected, alupco):
    found, drawings, leftover = rules.table_articles(cell)
    assert (found, drawings, leftover) == (expected, [], '')


@pytest.mark.parametrize(
    'cell',
    [
        '11.4',
        '14.5',
        '18.5',
        '20.5',
        '(Isolator 11.4mm)',
        '5 - 7 mm',
        '9 - 11 mm',
        '11 - 13 mm',
        'Inner glazing gasket 7 - 9 mm',
        'Isolator 20.5mm',
    ],
)
def test_page15_dimensions_never_become_components_or_questions(cell, alupco):
    assert rules.table_articles(cell) == ([], [], '')
    assert not rules.literal_article(cell.strip('()'), 'isolator')


@pytest.mark.parametrize('cell', ['34', '22', '6'])
def test_short_numbers_in_article_column_are_questions_not_components(cell, alupco):
    # Dimension-chain values (page 15: 34, 22, 6) are not IDs, but nothing in an article column is dropped silently.
    assert rules.table_articles(cell) == ([], [], cell)


def test_variant_suffix_is_never_split_into_a_second_component(alupco):
    found, _, _ = rules.table_articles('235 918-11.5 / 235 918-20.5')
    assert found == ['235 918-11.5', '235 918-20.5']
    assert '11.5' not in found and '20.5' not in found


def test_alupco_spellings_share_a_key_but_variants_stay_distinct(alupco):
    key = rules.article_key
    assert key('235 918') == key('235918') == key('235 918') == '235918'
    assert len({key('235918'), key('235 918-11.5'), key('235 918-20.5')}) == 3
    # One generic rule: spacing between digit groups never splits a component.
    assert rules.article_key('123 456') == rules.article_key('123456')


# --- 2. Strict relationship eligibility -----------------------------------------------

TOP = [0, 0, 1, 0.5]


def n(kind, box=(0.3, 0.2, 0.4, 0.3), detail='transom'):
    return dict(kind=kind, bbox=list(box), detail_id=detail)


def r(
    predicate='inserted_into',
    basis='drawing_reading',
    box=(0.3, 0.2, 0.45, 0.3),
    source='iso',
    target='tr',
    evidence='leader from isolator 235918 into transom chamber',
):
    return dict(
        source=source,
        target=target,
        predicate=predicate,
        basis=basis,
        condition=None,
        bbox=list(box),
        evidence=evidence,
    )


@pytest.mark.parametrize(
    'rel,source,target,status,reason',
    [
        (r(), n('isolator'), n('transom'), 'proposed', None),
        (r('fits_into'), n('glazing_spacer'), n('transom'), 'proposed', None),
        (r('seals against'), n('gasket'), n('glass'), 'proposed', None),
        (r('followed_by', source='p1', target='p2'), n('position'), n('position'), 'invalid', 'source_is_position'),
        (r('fixed_to'), n('dimension'), n('transom'), 'invalid', 'source_is_dimension'),
        (r('fixed_to', target='iso'), n('isolator'), n('isolator'), 'invalid', 'self_reference'),
        (r('near'), n('gasket'), n('transom'), 'unresolved', 'unrecognized_predicate'),
        (r(basis='inference'), n('isolator'), n('transom'), 'unresolved', 'inferred_not_observed'),
        (r(box=(0.3, 0.7, 0.4, 0.8)), n('isolator'), n('transom'), 'unresolved', 'evidence_outside_region'),
        (r(box=(0, 0, 1, 1)), n('isolator'), n('transom'), 'unresolved', 'no_evidence_locator'),
        (r(), n('isolator'), n('transom', box=(0.3, 0.7, 0.4, 0.8)), 'unresolved', 'target_outside_region'),
        (r(), n('isolator', detail='mullion'), n('transom'), 'unresolved', 'endpoints_in_different_details'),
        (r(), n('unresolved_reference'), n('transom'), 'unresolved', 'source_unresolved_reference'),
        (r(evidence=None), n('isolator'), n('transom'), 'unresolved', 'no_relationship_evidence'),
        (r(evidence='  '), n('isolator'), n('transom'), 'unresolved', 'no_relationship_evidence'),
    ],
)
def test_relationship_eligibility(rel, source, target, status, reason, alupco):
    actual, reasons = relationship_status(rel, source, target, False, scope=TOP)
    assert actual == status
    assert (reason in reasons) if reason else reasons == []


def test_model_error_disputes_an_otherwise_valid_relation(alupco):
    assert relationship_status(r(), n('isolator'), n('transom'), True, scope=TOP)[0] == 'disputed'


@pytest.mark.parametrize(
    'verdict,status,reason',
    [
        ('supported', 'proposed', None),
        ('unsupported', 'invalid', 'rejected_by_relationship_verification'),
        ('uncertain', 'unresolved', 'relationship_verification_uncertain'),
        ('missing', 'unresolved', 'relationship_not_verified'),
    ],
)
def test_relationship_verification_gates_eligibility(verdict, status, reason):
    actual, reasons = relationship_status(r(), n('isolator'), n('transom'), False, scope=TOP, verification=verdict)
    assert actual == status and ((reason in reasons) if reason else reasons == [])


# --- End to end through the real export -----------------------------------------------


class Page15(FakeBackend):
    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        reply = super().execute(task, prompt, schema, folder, heartbeat)
        if task == 'identity':
            reply['output'] = dict(ALUPCO)
        elif task == 'extraction':
            unit = read(folder / 'scope.json')
            y0, y1 = unit['bbox'][1], unit['bbox'][3]
            box = lambda a, b: [0.2, y0 + (y1 - y0) * a, 0.8, y0 + (y1 - y0) * b]
            node = lambda i, kind, article, label, d='transom': dict(
                id=i,
                detail_id=d,
                article_id=article,
                kind=kind,
                label=label,
                material=None,
                quantity=None,
                callout=None,
                bbox=box(0.3, 0.5),
            )
            rel = lambda s, p, t, basis='drawing_reading', evidence='leader line in section', d=None: dict(
                source=s, predicate=p, target=t, basis=basis, condition=None, bbox=box(0.3, 0.5), evidence=evidence
            )
            rows = [
                ['Art.-Nr. 235 918-11.5 (Isolator 11.4mm)', '11.4'],
                ['Art.-Nr. 235 918-20.5 (Isolator 20.5mm)', '20.5'],
                ['Art.-Nr. 235 545', '5 - 7 mm'],
                ['Art.-Nr. 237 351', '11 - 13 mm'],
            ]
            # What a reader transcribes from page 15 (callouts and table cells). 32477 is printed but
            # never claimed as a node; 99999 is claimed below but is NOT printed (a hallucination).
            reply['output']['source_text'] = [
                dict(text=s, bbox=box(0.1, 0.2))
                for s in (
                    'Isolator 235918 (20.5mm)',
                    'Glazing gasket 235456',
                    'Glazing spacer 32476',
                    'Spandrel frame 32477',
                    'Art.-Nr. 235 918-11.5',
                    'Art.-Nr. 235 545',
                    'Art.-Nr. 237 351',
                )
            ]
            reply['output']['extraction'] = dict(
                pdf_page=unit['pdf_page'],
                page_kind='detail',
                details=[
                    dict(id='transom', title='Transom section', drawing_refs=[], bbox=box(0.1, 0.9)),
                    dict(id='steps', title='Installation positions', drawing_refs=[], bbox=box(0.1, 0.9)),
                ],
                nodes=[
                    node('iso', 'isolator', '235918', 'Isolator 235918 (20.5mm)'),
                    node('iso2', 'isolator', '235 918', 'Isolator'),
                    node('gk', 'gasket', '235456', 'Glazing gasket'),
                    node('sp', 'glazing_spacer', '32476', 'Glazing spacer'),
                    node('tr', 'transom', None, 'Transom'),
                    node('ghost', 'bracket', '99999', 'Bracket'),
                    node('dim', 'dimension', '20.5', 'Isolator size'),
                    node('p1', 'position', None, 'Position 1', 'steps'),
                    node('p2', 'position', None, 'Position 2', 'steps'),
                ],
                relations=[
                    rel('iso', 'inserted_into', 'tr'),
                    rel('sp', 'fits_into', 'tr'),
                    rel('gk', 'near', 'tr'),
                    rel('p1', 'followed_by', 'p2'),
                    rel('gk', 'seals_against', 'tr', evidence=None),
                    rel('iso', 'fixed_to', 'gk', basis='inference'),
                    rel('sp', 'supports', 'p1'),
                    rel('ghost', 'fixed_to', 'tr'),
                ],
                measurements=[],
                instructions=[],
                unresolved=[],
                tables=[
                    dict(
                        id='t',
                        title='Rubber gaskets & isolators',
                        columns=['Art.-Nr.', 'Size'],
                        units=[None, None],
                        rows=[dict(cells=c, bbox=box(0.6, 0.7)) for c in rows],
                        footnotes=[],
                        bbox=box(0.55, 0.8),
                    )
                ],
            )
        return reply


def test_page15_export(tmp_path):
    pdf = pdf_file(tmp_path / 'fixture.pdf')
    run = Path(
        FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=10, backend_factory=lambda run, budget: Page15([]))(
            pdf_url=pdf.as_uri()
        ).output_directory
    )
    data = run / 'data'
    components = {c['article_id']: c for c in read(data / 'internal' / 'components.json')}
    assert set(components) == {'235918', '235456', '32476', '235918-11.5', '235918-20.5', '235545', '237351'}
    literals = {o['literal_article_id'] for o in components['235918']['observations']}
    assert literals == {'235918', '235 918'}  # both printed spellings retained, one component
    entities = {e['id']: e for e in read(data / 'internal' / 'entities.json')}
    assert entities['ghost']['article_status'] == 'ungrounded_article' and entities['ghost']['component_id'] is None
    assert entities['gk']['article_grounded'] is True
    assert any(q['category'] == 'ungrounded_article' and q['message'] == '99999' for q in read(data / 'questions.json'))
    status = {(x['source'], x['predicate'], x['target']): x for x in read(data / 'internal' / 'relationships.json')}
    expected = {
        ('iso', 'inserted_into', 'tr'): 'proposed',  # the isolator is numbered: verified, though the transom is not
        ('sp', 'fits_into', 'tr'): 'proposed',  # the spacer is numbered: verified, though the transom is not
        ('gk', 'near', 'tr'): 'unresolved',
        ('p1', 'followed_by', 'p2'): 'invalid',
        ('gk', 'seals_against', 'tr'): 'unresolved',
        ('iso', 'fixed_to', 'gk'): 'unresolved',
        ('sp', 'supports', 'p1'): 'invalid',
        ('ghost', 'fixed_to', 'tr'): 'unresolved',
    }
    assert {k: v['relationship_status'] for k, v in status.items()} == expected
    assert status[('sp', 'fits_into', 'tr')]['canonical_predicate'] == 'inserted_into'
    for row in status.values():
        assert row['graph_eligible'] == (row['relationship_status'] == 'proposed')
        assert row['human_confirmed'] is False
    questions = read(data / 'questions.json')
    assert not [q for q in questions if q['category'] == 'unparsed_table_article_cell']
    assert any(q['category'] == 'unresolved_article_label' and q['message'] == '20.5' for q in questions)
    assert 'source_article_ungrounded' in status[('ghost', 'fixed_to', 'tr')]['status_reasons']
