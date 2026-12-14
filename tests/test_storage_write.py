"""Files are written atomically and no temporary file stays behind."""

from cwc_catalogue.core.storage import read, write_text

def test_a_file_is_replaced_whole_and_no_temporary_file_stays(tmp_path):
    path = tmp_path / 'work' / 'jobs.json'
    write_text(path, '{"a": 1}')
    write_text(path, '{"a": 2}')
    assert read(path) == {'a': 2} and [p.name for p in path.parent.iterdir()] == ['jobs.json']
