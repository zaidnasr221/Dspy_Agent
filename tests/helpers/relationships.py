"""Synthetic curtain-wall sections and the backend that returns them, for relationship tests."""

from facade_dspy.contracts.schema import validate_output
from facade_dspy.core.storage import read
from helpers.pipeline import FakeBackend


def record(pid, pages, label='', record_id=None, **fields):
    occ = [
        dict(
            label=label,
            callout=None,
            canonical_id=f'{pid}:{p}',
            canonical_detail_id=f'd{p}',
            provenance=dict(pdf_page=p, bbox=[0.1, 0.1, 0.2, 0.2]),
        )
        for p in pages
    ]
    return dict(profile_id=pid, record_id=record_id or pid, occurrences=occ, table_observations=[], **fields)


def gold_detail():
    src = [dict(page=42, kind='detail')]
    return validate_output(
        dict(
            catalogue='demo',
            page=42,
            detail_id='d',
            title='Transom',
            system=dict(type='CC', evidence_status='explicit'),
            article_database=[
                dict(
                    profile_id='32374',
                    profile_role='pressure_plate',
                    article_type='bar',
                    evidence_status='explicit',
                    sources=src,
                    depth=dict(value=11, unit='mm'),
                ),
                dict(
                    profile_id=None,
                    label='Transom',
                    profile_role='transom',
                    article_type='bar',
                    evidence_status='explicit',
                    sources=src,
                ),
                dict(
                    profile_id=None,
                    label='screw',
                    profile_role='screw',
                    article_type='piece',
                    evidence_status='visual',
                    inference_reason='drawn',
                    sources=src,
                ),
            ],
            assembly_database=[
                dict(
                    assembly_id='a',
                    detail_id='d',
                    page=42,
                    relation='fixed',
                    evidence=src,
                    evidence_status='visual',
                    inference_reason='drawn',
                    participants=[dict(article='32374', role='fixed_part'), dict(article='Transom', role='host')],
                    fastener_assigned=dict(article_id=None, type='screw', engages_in='Transom'),
                )
            ],
        )
    )


BOX = [0.1, 0.1, 0.6, 0.6]


def node(i, label, article=None, kind='part', **kw):
    return dict(
        dict(
            id=i,
            detail_id='d',
            article_id=article,
            kind=kind,
            label=label,
            material=None,
            quantity=None,
            callout=article,
            bbox=BOX,
        ),
        **kw,
    )


def cc_section():
    nodes = [
        node('pp', 'Pressure plate', 'PP100', article_type='bar'),
        node('cc', 'Cover cap', 'CC200'),
        node('iso', '235918 14.5(mm)', '235918', kind='isolator'),
        node('tr', 'Transom'),
        node('sc', 'screw', kind='fastener'),
        node('gl', 'glass', kind='glass'),
    ]
    relations = [
        dict(
            source='pp',
            predicate='fixed_to',
            target='tr',
            basis='drawing_reading',
            condition=None,
            bbox=BOX,
            evidence='screw drawn through pressure plate and isolator into transom',
            relation_type='fixed',
            fastener_id='sc',
            passes_through=['pp', 'iso'],
            engages_in='tr',
            insertion_direction='exterior_to_interior',
        ),
        dict(
            source='cc',
            predicate='clipped_into',
            target='pp',
            basis='drawing_reading',
            condition=None,
            bbox=BOX,
            evidence='cover cap legs engaged on pressure plate',
            relation_type='insertion',
        ),
        dict(
            source='gl',
            predicate='clamped_by',
            target='pp',
            basis='drawing_reading',
            condition=None,
            bbox=BOX,
            evidence='glass edge between gasket and pressure plate',
            relation_type='clamped',
        ),
    ]
    measurements = [
        dict(
            subject='pp',
            property='spacing',
            value=300,
            unit='mm',
            datum=None,
            condition=None,
            bbox=BOX,
            evidence='max 300 c/c',
            bound='maximum',
        ),
        dict(
            subject='sc',
            property='edge_spacing',
            value=50,
            unit='mm',
            datum=None,
            condition=None,
            bbox=BOX,
            evidence='50 to dimension line',
            edge_reference=dict(rail_end='x0', measured_from='dimension_line', offset=-5, offset_unit='mm'),
        ),
    ]
    return dict(
        pdf_page=1,
        page_kind='detail',
        details=[
            dict(
                id='d',
                title='Transom section',
                drawing_refs=[],
                bbox=BOX,
                system_type='CC',
                view_type='assembly_section_2d',
            )
        ],
        nodes=nodes,
        relations=relations,
        measurements=measurements,
        tables=[],
        instructions=[
            dict(
                detail_id='d',
                sequence=None,
                text='Refer next page for isolator sizes',
                condition=None,
                article_refs=['235918'],
                bbox=BOX,
            )
        ],
        unresolved=[],
    )


def table_page():
    rows = [
        dict(cells=['235 918-14.5', 'Isolator 14.5mm', '10'], bbox=BOX),
        dict(cells=['235 918-11.4', 'Isolator 11.5mm', '10'], bbox=BOX),
        dict(cells=['PP100', 'Pressure plate', '11'], bbox=BOX),
    ]
    return dict(
        pdf_page=2,
        page_kind='table',
        details=[dict(id='d', title='Profile table', drawing_refs=[], bbox=BOX, view_type='table')],
        nodes=[],
        relations=[],
        measurements=[],
        instructions=[],
        unresolved=[],
        tables=[
            dict(
                id='t',
                title='Profiles',
                columns=['Art.No.', 'Description', 'Depth'],
                units=[None, None, 'mm'],
                rows=rows,
                footnotes=[],
                bbox=BOX,
            )
        ],
    )


class PipelineBackend(FakeBackend):
    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        reply = super().execute(task, prompt, schema, folder, heartbeat)
        if task == 'identity':
            reply['output']['evidence_pages'] = [1]
        if task == 'extraction':
            unit = read(folder / 'scope.json')
            page = cc_section() if unit['pdf_page'] == 1 else table_page()
            texts = ['PP100', 'CC200', '235918', '235 918-14.5', '235 918-11.4']
            reply['output'] = dict(
                unit_id=unit['unit_id'], extraction=page, source_text=[dict(text=t, bbox=BOX) for t in texts]
            )
        return reply


def semi_section():
    page = cc_section()
    page['nodes'] += [
        node('mu', 'Mullion'),
        node('ss', 'Structural silicone', kind='sealant'),
        node('gs', 'Glass support', kind='setting block'),
    ]
    page['details'][0]['system_type'] = 'semi-SG'
    page['relations'] += [
        dict(
            source='gl',
            predicate='bonded_to',
            target='mu',
            basis='drawing_reading',
            condition=None,
            bbox=BOX,
            evidence='structural silicone bead between glass and mullion',
            relation_type='bonded',
            participants=[
                dict(node_id=n, role=r) for n, r in [('gl', 'infill'), ('mu', 'host'), ('ss', 'structural_bond')]
            ],
        ),
        dict(
            source='ss',
            predicate='bonded_to',
            target='mu',
            basis='drawing_reading',
            condition=None,
            bbox=BOX,
            evidence='silicone bead on mullion face',
            relation_type='bonded',
        ),
        dict(
            source='gs',
            predicate='supports',
            target='gl',
            basis='drawing_reading',
            condition=None,
            bbox=BOX,
            evidence='glass support under glass at transom',
            relation_type='supported',
        ),
    ]
    return page
