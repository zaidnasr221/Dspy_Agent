"""The detail-output pieces the value tests build: an evidence reference, an article row, a detail output."""

def ref(page, kind='table', text=None):
    """The evidence of a value: one printed place on a page."""
    return [dict(page=page, kind=kind, bbox=None, text=text)]

def article_row(occurrence, profile_id='G1', role='gasket', label=None, other=None, conflicts=(), **values):
    """One article as a detail read it (schema.ArticleRecord), with its values."""
    row = dict(profile_id=profile_id, profile_role=role, label=label or profile_id, evidence_status='explicit')
    row.update(sources=[], other=other or {}, missing_information=[], conflicts=list(conflicts), system=[])
    return dict(row, occurrence_id=occurrence, role_clarification=None, **values)

def detail_output(page, view='table', rows=(), assemblies=(), angles=(), system=None):
    """One detail's output (schema.DetailOutput): its rows, relations and angles."""
    return dict(
        page=page,
        view_type=view,
        detail_id=f'd{page}{view}',
        title='t',
        position=None,
        system=dict(type=system, evidence=[], evidence_status='visual' if system else 'unresolved'),
        article_database=list(rows),
        assembly_database=list(assemblies),
        angles=list(angles),
    )

def sized(other, depth=None):
    """An article record with only the sizes the constraint is chosen from."""
    return dict(other=other, depth=depth, conflicts=[], missing_information=[])
