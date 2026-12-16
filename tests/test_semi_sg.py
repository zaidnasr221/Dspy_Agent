"""semi-SG: a detail showing a CC part and structural silicone together (engineer 2026-12-16)."""

def test_the_reader_is_told_semi_sg_by_its_parts_and_the_schema_takes_it():
    from cwc_catalogue.contracts.prompts import render_reading_rules
    from cwc_catalogue.contracts.schema import Detail

    rules = render_reading_rules()
    rules = rules if isinstance(rules, str) else rules[0]
    assert 'semi-SG when it shows one of those and also structural silicone' in rules
    assert 'weather-seal silicone' in rules  # only structural silicone counts
    box = [0, 0, 1, 1]
    assert Detail(id='d1', title='t', drawing_refs=[], bbox=box, system_type='semi-SG').system_type == 'semi-SG'
