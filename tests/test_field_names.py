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
