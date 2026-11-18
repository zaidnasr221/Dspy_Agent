"""Detail output, page spans and answers for the DSPy step tests."""

from facade_dspy.contracts.schema import validate_output


BOX = [0.1, 0.1, 0.2, 0.2]


def output():
    src = [dict(page=7, kind='detail')]
    return validate_output(
        dict(
            catalogue='demo',
            page=7,
            detail_id='d7',
            title='Toggle elevation',
            view_type=None,
            system=dict(type='SG', evidence_status='explicit'),
            article_database=[
                dict(
                    profile_id='T1',
                    label='Toggle',
                    profile_role='toggle',
                    article_type='piece',
                    evidence_status='explicit',
                    sources=src,
                ),
                dict(
                    profile_id='X9',
                    label='Unknown insert',
                    profile_role='other',
                    role_clarification='insert',
                    article_type=None,
                    evidence_status='explicit',
                    sources=src,
                ),
                dict(
                    profile_id='M1',
                    label='Mullion',
                    profile_role='mullion',
                    article_type='bar',
                    evidence_status='explicit',
                    sources=src,
                ),
            ],
            assembly_database=[
                dict(
                    assembly_id='a1',
                    detail_id='d7',
                    page=7,
                    relation='other',
                    relation_clarification='toggle on mullion',
                    participants=[dict(article='T1', role='source'), dict(article='M1', role='target')],
                    evidence=[dict(page=7, kind='detail', text='toggle drawn in mullion groove')],
                    evidence_status='visual',
                    inference_reason='drawn',
                )
            ],
        )
    )


class Backend:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def execute(self, task, prompt, schema, folder, heartbeat):
        self.calls.append(schema['title'])
        answer = self.answers[schema['title']]
        return dict(output=answer.pop(0) if isinstance(answer, list) else answer, raw_response=None)


SPANS = {
    7: [
        dict(
            text='Elevation Insert 150 mm max. 300 mm offset 10 mm toggle clipped into mullion groove screw through toggle into mullion',
            bbox=BOX,
        )
    ]
}


GOOD = {
    'DrawingDecision': dict(
        view_type='assembly_orthographic', reason='elevation of a mullion with toggles', evidence='Elevation'
    ),
    'FWRDecision': dict(article_type='piece', reason='discrete insert placed at intervals', evidence='Insert'),
    'PieceSpacing': dict(
        edge_spacing=dict(printed_value=150, unit='mm', rail_end='x0', measured_from='dimension_line', offset=-10),
        spacing=dict(value=300, unit='mm', bound='maximum'),
        evidence='150 mm max. 300 mm offset 10 mm',
    ),
    'RelationDecision': dict(relation='insertion', evidence='toggle clipped into mullion groove'),
}
