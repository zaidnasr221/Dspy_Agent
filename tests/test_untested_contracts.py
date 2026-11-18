"""Behaviour that had no test: the pipeline stopping on its budget and resuming, system detection
from retention claims, and every rule of the validators (one row = one broken input + its message)."""

import copy
from pathlib import Path

import pytest

from facade_dspy.contracts import schema
from facade_dspy.core.storage import read
from facade_dspy.knowledge.rules import detail_system
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, page_result, pdf_file


# --- 1. budget stop in the pipeline ------------------------------------------------------------


class PayingBackend(FakeBackend):
    """FakeBackend that reserves and settles a fixed cost through the run's Budget, like a real backend."""

    COST = 0.1

    def __init__(self, calls, budget):
        super().__init__(calls)
        self.budget = budget

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        attempt = self.budget.reserve(f'{task}:{folder}', dict(backend='paying fake'), amount=self.COST)
        reply = super().execute(task, prompt, schema, folder, heartbeat)
        self.budget.settle(attempt, dict(total_cost_usd=self.COST))
        return reply


def test_run_stops_on_its_budget_keeps_finished_pages_and_resumes(tmp_path):
    pdf, calls = pdf_file(tmp_path / 'fixture.pdf'), []
    factory = lambda run, budget: PayingBackend(calls, budget)
    # identity + page 1 (extraction, review, relation check) = 4 calls of 0.10; the 5th does not fit.
    first = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=0.45, reserve_usd=0.1, backend_factory=factory)
    result = first(pdf_url=pdf.as_uri())
    run = Path(result.output_directory)
    assert result.coverage['status'] == 'budget_stopped'
    assert result.coverage['complete_proposal_pages'] == [1] and result.coverage['remaining_pages'] == [2]
    assert len(calls) == 4
    spent = read(run / 'cost_summary.json')
    assert spent['reported_cost_usd'] == pytest.approx(0.4) and spent['committed_estimate_usd'] <= 0.45
    # Same folder, larger cumulative budget: only page 2 is read; nothing done before is paid again.
    calls.clear()
    again = FacadeExtractionAgent(out=tmp_path / 'runs', budget_usd=1, reserve_usd=0.1, backend_factory=factory)
    result = again(pdf_url=pdf.as_uri())
    assert result.coverage['complete_proposal_pages'] == [1, 2]
    assert sorted(calls) == ['extraction', 'relation_check', 'review']
    assert read(run / 'cost_summary.json')['reported_cost_usd'] == pytest.approx(0.7)


# --- 2. system detection -------------------------------------------------------------------------

NODES = [
    dict(id='g', label='Glass pane', kind='component_instance'),
    dict(id='p', label='Pressure plate', kind='component_instance'),
    dict(id='s', label='Structural silicone', kind='component_instance'),
    dict(id='t', label='Toggle', kind='component_instance'),
    dict(id='m', label='Mullion', kind='component_instance'),
]


def claim(source, predicate, target, basis='explicit_text', evidence='printed note', eligible=True):
    return dict(
        source=source, predicate=predicate, target=target, basis=basis, evidence=evidence, graph_eligible=eligible
    )


@pytest.mark.parametrize(
    'relations,kind,status',
    [
        ([claim('g', 'clamped_by', 'p')], 'CC', 'explicit'),
        ([claim('g', 'bonded_to', 's')], 'SG', 'explicit'),
        ([claim('g', 'clamped_by', 't')], 'SG', 'explicit'),
        ([claim('g', 'clamped_by', 'p'), claim('g', 'bonded_to', 's')], 'semi-SG', 'explicit'),
        ([claim('g', 'clamped_by', 'p', basis='drawing_reading')], 'CC', 'visual'),
        ([claim('g', 'clamped_by', 'p'), claim('g', 'bonded_to', 's', basis='drawing_reading')], 'semi-SG', 'visual'),
        ([claim('g', 'clamped_by', 'p', evidence='')], None, 'unresolved'),  # no evidence
        ([claim('g', 'clamped_by', 'p', evidence='   ')], None, 'unresolved'),
        ([claim('g', 'clamped_by', 'p', eligible=False)], None, 'unresolved'),  # not graph_eligible
        ([claim('m', 'clamped_by', 'p')], None, 'unresolved'),  # no glass or infill
        ([claim('g', 'bonded_to', 'p')], None, 'unresolved'),  # wrong mechanism
        ([], None, 'unresolved'),
    ],
    ids=[
        'CC',
        'SG-silicone',
        'SG-toggle',
        'semi-SG',
        'visual',
        'semi-SG-visual',
        'no-evidence',
        'blank-evidence',
        'not-eligible',
        'no-glass',
        'wrong-mechanism',
        'no-claims',
    ],
)
def test_detail_system(relations, kind, status):
    result = detail_system(NODES, relations)
    assert (result['type'], result['evidence_status']) == (kind, status)
    assert len(result['evidence']) == (len(relations) if kind else 0)


# --- 3. validators -------------------------------------------------------------------------------


def _set(path, item):
    def change(value):
        *keys, last = path
        target = value
        for key in keys:
            target = target[key]
        target[last] = item

    return change


@pytest.mark.parametrize(
    'change,message',
    [
        (_set(['pdf_page'], 8), 'Wrong source page'),
        (lambda v: v['nodes'].append(dict(v['nodes'][0])), 'Duplicate local IDs'),
        (lambda v: v['details'].append(dict(v['details'][0])), 'Duplicate local IDs'),
        (_set(['nodes', 0, 'detail_id'], 'x'), 'Unknown detail: x'),
        (_set(['relations', 0, 'target'], 'x'), 'Relation references undefined node: a -> x'),
        (
            _set(['relations', 0, 'participants'], [dict(node_id='x', role='source')]),
            'participant references undefined node',
        ),
        (_set(['measurements', 0, 'subject'], 'x'), 'Measurement references undefined subject: x'),
        (
            lambda v: v['instructions'].append(
                dict(
                    detail_id='x',
                    sequence=1,
                    text='Fit gasket',
                    condition=None,
                    article_refs=[],
                    bbox=[0.1, 0.1, 0.2, 0.2],
                )
            ),
            'Instruction references undefined detail',
        ),
        (_set(['tables', 0, 'units'], [None]), 'Inconsistent table width: t'),
        (_set(['nodes', 0, 'bbox'], [0.5, 0.1, 0.2, 0.2]), 'Invalid source bounding box'),
        (_set(['nodes', 0, 'bbox'], [0.1, 0.1, 1.2, 0.2]), 'Invalid source bounding box'),
        (lambda v: v['tables'].append(copy.deepcopy(v['tables'][0])), 'Duplicate table IDs'),
        (_set(['page_kind'], 'تفصيلة'), 'page_kind must use the English vocabulary'),
        (_set(['nodes', 0, 'kind'], 'مكون'), 'node kind must use the English vocabulary'),
        (_set(['relations', 0, 'predicate'], 'مثبت_بـ'), 'predicate must use the English vocabulary'),
        (_set(['measurements', 0, 'property'], 'عرض'), 'measurement property must use the English vocabulary'),
    ],
    ids=[
        'page',
        'dup-node',
        'dup-detail',
        'unknown-detail',
        'undefined-node',
        'participant',
        'subject',
        'instruction',
        'table-width',
        'bbox-order',
        'bbox-range',
        'dup-table',
        'arabic-page-kind',
        'arabic-kind',
        'arabic-predicate',
        'arabic-property',
    ],
)
def test_validate_rejects(change, message):
    schema.validate(page_result(7), 7)  # the unbroken page is valid
    value = page_result(7)
    change(value)
    with pytest.raises(ValueError, match=message):
        schema.validate(value, 7)


def test_validate_keeps_a_stray_non_english_printed_word():
    value = page_result(7)
    value['nodes'][0]['label'] = 'ماسك زجاج'
    value['tables'][0]['rows'][0]['cells'] = ['A100', '٥٢ مم']
    assert schema.validate(value, 7)['nodes'][0]['label'] == 'ماسك زجاج'


SRC = [dict(page=7, kind='detail')]


def output():
    return dict(
        catalogue='demo',
        page=7,
        detail_id='d7',
        system=dict(type='CC', evidence_status='explicit'),
        article_database=[
            dict(
                profile_id='A1',
                occurrence_id='o1',
                profile_role='mullion',
                article_type='bar',
                evidence_status='explicit',
                sources=SRC,
            ),
            dict(
                profile_id='S1',
                occurrence_id='o2',
                profile_role='other',
                role_clarification='screw',
                article_type='piece',
                evidence_status='explicit',
                sources=SRC,
            ),
        ],
        assembly_database=[
            dict(
                assembly_id='r1',
                detail_id='d7',
                page=7,
                relation='fixed',
                participants=[
                    dict(article='S1', role='source', occurrence_id='o2'),
                    dict(article='A1', role='target', occurrence_id='o1'),
                ],
                fastener_assigned=dict(article_id='S1', type='screw', occurrence_id='o2'),
                evidence=SRC,
                evidence_status='explicit',
            )
        ],
    )


def _fastener(**fields):
    def change(value):
        value['assembly_database'][0]['fastener_assigned'].update(fields)

    return change


def _participant(index, **fields):
    def change(value):
        value['assembly_database'][0]['participants'][index].update(fields)

    return change


@pytest.mark.parametrize(
    'change,message',
    [
        (_set(['article_database', 0, 'spacing'], dict(value=300, unit='mm')), 'only belong to pieces'),
        (_set(['article_database', 1, 'role_clarification'], ' '), "profile_role 'other' needs role_clarification"),
        (_set(['article_database', 0, 'evidence_status'], 'visual'), 'Visual evidence needs inference_reason'),
        (_set(['assembly_database', 0, 'relation'], 'other'), "relation 'other' needs relation_clarification"),
        (
            _set(['assembly_database', 0, 'relation'], 'clamped'),
            "fastener_assigned is only allowed when relation is 'fixed'",
        ),
        (_set(['assembly_database', 0, 'evidence_status'], 'visual'), 'Visual evidence needs inference_reason'),
        (_set(['system', 'type'], 'semi-SG'), 'semi-SG details need system_part on every relation'),
        (_participant(0, occurrence_id='o1'), 'Participant occurrence does not match its article'),
        (_fastener(occurrence_id='o9'), 'Unknown fastener occurrence'),
        (_fastener(passes_through=['A1'], path_occurrence_ids=['o2']), 'Fastener path occurrence does not match'),
        (_fastener(passes_through=['A1'], path_occurrence_ids=[]), None),  # no occurrence IDs: not checked
        (_fastener(engages_in='A1', engages_in_occurrence_id='o2'), 'Fastener engagement occurrence does not match'),
        (_participant(1, article='Z9', occurrence_id=None), 'Relation references unknown article: Z9'),
        (_fastener(engages_in='Z9'), 'Relation references unknown article: Z9'),
    ],
    ids=[
        'spacing-on-bar',
        'other-role',
        'visual-article',
        'other-relation',
        'fastener-not-fixed',
        'visual-assembly',
        'semi-SG',
        'participant-occurrence',
        'fastener-occurrence',
        'fastener-path',
        'fastener-path-unchecked',
        'fastener-engagement',
        'unknown-participant',
        'unknown-engagement',
    ],
)
def test_validate_output_rejects(change, message):
    schema.validate_output(output())
    value = output()
    change(value)
    if message is None:
        schema.validate_output(value)
        return
    with pytest.raises(ValueError, match=message):
        schema.validate_output(value)


OCC = [dict(page=7, detail_id='d7')]


def databases():
    article = lambda pid, role, kind: dict(
        profile_id=pid, profile_role=role, article_type=kind, occurrences=OCC, evidence_status='explicit'
    )
    articles = dict(catalogue='demo', articles=[article('A1', 'mullion', 'bar'), article('T1', 'toggle', 'piece')])
    assemblies = dict(
        catalogue='demo',
        assemblies=[
            dict(
                catalogue='demo',
                assembly_id='r1',
                detail_id='d7',
                page=7,
                relation='insertion',
                participants=[dict(article='T1', role='source'), dict(article='A1', role='target')],
                evidence=SRC,
                evidence_status='explicit',
            )
        ],
    )
    return articles, assemblies


@pytest.mark.parametrize(
    'change,message',
    [
        (lambda a, s: a['articles'].append(copy.deepcopy(a['articles'][0])), 'duplicate profile_id'),
        (lambda a, s: a['articles'][0].update(spacing=dict(value=300, unit='mm')), 'only belong to pieces: A1'),
        (
            lambda a, s: s['assemblies'][0].update(fastener_assigned=dict(article_id=None, type='screw')),
            "fastener_assigned is only allowed when relation is 'fixed'",
        ),
        (lambda a, s: s['assemblies'][0].update(relation='other'), "relation 'other' needs relation_clarification"),
        (
            lambda a, s: s['assemblies'][0]['participants'][1].update(article='Z9'),
            'Assembly participant not in Article DB: Z9',
        ),
    ],
    ids=['duplicate-id', 'spacing-on-bar', 'fastener-not-fixed', 'other-relation', 'unknown-participant'],
)
def test_validate_deliverables_rejects(change, message):
    schema.validate_deliverables(*databases())
    articles, assemblies = databases()
    change(articles, assemblies)
    with pytest.raises(ValueError, match=message):
        schema.validate_deliverables(articles, assemblies)


def review():
    relation = {'relation': 'fixed', 'role': 'source', 'with': ['A1'], 'fastener': 'screw', 'page': 7, 'system': 'CC'}
    article = dict(
        profile_id='T1',
        profile_role='toggle',
        article_type='piece',
        depth=None,
        edge_spacing='50 mm',
        spacing='max 300 mm',
        quantity=None,
        material=None,
        finish=None,
        color=None,
        other={},
        pages=[7, 9],
        relations=[relation],
    )
    return dict(catalogue='demo', articles=[article])


def _article(**fields):
    def change(value):
        value['articles'][0].update(fields)

    return change


def _relation(**fields):
    def change(value):
        value['articles'][0]['relations'][0].update(fields)

    return change


@pytest.mark.parametrize(
    'change,message',
    [
        (_relation(fastener=None), 'fastener must be omitted when unavailable'),
        (_relation(system=None), 'system must be omitted when unavailable'),
        (_relation(relation='clamped'), 'fastener only belongs to fixed'),
        (_article(article_type='bar'), 'spacing only belongs to pieces'),
        (_article(conflicts=[]), 'conflicts must be omitted when empty'),
        (_article(pages=[9, 7]), 'pages must be sorted and unique'),
        (_article(pages=[7, 7]), 'pages must be sorted and unique'),
        (_article(other={'bbox': '0 0 1 1'}), 'Internal metadata is not reviewer data'),
        (_article(other={'occurrence_id': 'o1'}), 'Internal metadata is not reviewer data'),
        (lambda v: v['articles'].append(copy.deepcopy(v['articles'][0])), 'Duplicate profile_id in review'),
    ],
    ids=[
        'fastener-null',
        'system-null',
        'fastener-not-fixed',
        'spacing-on-bar',
        'empty-conflicts',
        'pages-order',
        'pages-duplicate',
        'bbox-in-other',
        'internal-id-in-other',
        'duplicate-article',
    ],
)
def test_review_view_rejects(change, message):
    schema.ReviewView.model_validate(review())
    value = review()
    change(value)
    with pytest.raises(ValueError, match=message):
        schema.ReviewView.model_validate(value)
