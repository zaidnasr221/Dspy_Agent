"""A valid detail output to break in output-contract tests."""

BOX = [0.1, 0.1, 0.2, 0.2]


SRC = [dict(page=42, kind='detail', bbox=BOX, text='A1')]


def article(pid, role, kind='bar', **kw):
    return {**dict(profile_id=pid, profile_role=role, article_type=kind, sources=SRC, evidence_status='explicit'), **kw}


def detail(**kw):
    value = dict(
        catalogue='demo.pdf',
        page=42,
        detail_id='d1',
        view_type='profile_2d',
        system=dict(type='CC', evidence=['pressure plate'], evidence_status='explicit'),
        article_database=[
            article('A1', 'pressure_plate'),
            article('A2', 'transom'),
            article(
                None, 'screw', 'piece', label='Screw', evidence_status='visual', inference_reason='drawn on centreline'
            ),
        ],
        assembly_database=[
            dict(
                assembly_id='a1',
                detail_id='d1',
                page=42,
                relation='fixed',
                participants=[dict(article='A1', role='fixed_part'), dict(article='A2', role='host')],
                fastener_assigned=dict(article_id=None, type='screw', passes_through=['A1'], engages_in='A2'),
                evidence=SRC,
                evidence_status='explicit',
            )
        ],
    )
    value.update(kw)
    return value
