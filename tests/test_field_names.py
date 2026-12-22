"""knowledge/field_names.json: every name a field is read by, in one file, field by field."""

from collections import Counter

from cwc_catalogue.knowledge import rules
from cwc_catalogue.postprocess.articles import field_name

def test_a_column_name_belongs_to_one_field_and_reads_as_it():
    names = [
        n
        for entry in rules.knowledge('field_names').values()
        if isinstance(entry, dict)
        for n in entry.get('column_names', ())
    ]
    assert [n for n, count in Counter(names).items() if count > 1] == []
    for name, field in rules.column_aliases().items():
        assert field_name(name) == field and field_name(name.replace('_', ' ').upper()) == field

def test_the_old_knowledge_files_are_gone():
    assert not {'field_aliases.json', 'printed_size.json', 'printed_angle.json'} & {
        p.name for p in rules.KNOWLEDGE_DIR.glob('*.json')
    }

def test_a_glazing_or_glass_thickness_column_with_its_unit_is_the_infill():
    from cwc_catalogue.postprocess.composites import INFILL_WORDS
    from cwc_catalogue.postprocess.names import infill_name

    for header in ('Glazing mm', 'xGl', 'Infill mm'):
        assert infill_name(field_name(header), dict(value=6)), header
    for header in ('Glazing bead', 'Glazing adaptor', 'Glazing'):
        assert not infill_name(field_name(header), dict(value=6)), header
    assert INFILL_WORDS.search('Glazing mm 4') and not INFILL_WORDS.search('Glazing bead 4')

def test_profile_number_and_ref_columns_hold_article_ids_and_a_package_is_a_packing_unit():
    for header in ('Profile #', 'Profile Number', 'Profile No.', 'Ref', 'Ref.', 'Reference', 'Art.-Nr.'):
        assert rules.article_column(header), header
    for header in ('Profile depth', 'Refill', 'Number of clips', 'Drawing reference'):
        assert not rules.article_column(header), header
    assert field_name('Pieces / package') == 'packing_unit' and field_name('Pcs/VE') == 'packing_unit'
