"""infill_constraint: the infill a part is used with, from a selection table (engineer 2026-12-15)."""

def test_the_infill_column_is_the_parts_infill_constraint_as_printed():
    from cwc_catalogue.output.published import _infill, _infill_values

    assert _infill('infill_mm') and _infill('glass_thickness') and _infill('Infill')
    assert not _infill('length_edge_as_per_infill_dim') and not _infill('nominal_space')  # a rule, not a constraint
    facts = [dict(value='6 mm | 9 (44.2) mm | 20 mm'), dict(value='6mm glass or composite sh. mm | 34.76', unit='mm')]
    # numbers in mm, text as printed (the column's unit is not part of a text cell), each value once
    assert _infill_values(facts, 'mm') == [6, '9 (44.2)', 20, '6mm glass or composite sh.', 34.76]
    assert _infill_values([], 'mm') is None
