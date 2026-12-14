"""The PDF text layer given to the reader: the region's lines with their boxes."""

def test_the_reader_gets_the_region_s_text_lines_with_their_boxes():
    from cwc_catalogue.document.source import region_text

    record = dict(
        native_lines=[
            dict(text='A100 cover cap', bbox=[0.10, 0.20, 0.30, 0.22]),
            dict(text='B200', bbox=[0.70, 0.80, 0.75, 0.82]),
        ]
    )
    assert region_text(record, [0, 0, 0.5, 0.5]) == '[0.100, 0.200, 0.300, 0.220] A100 cover cap\n'
    assert region_text(dict(native_lines=[]), [0, 0, 1, 1]) == ''  # a scanned page: nothing
