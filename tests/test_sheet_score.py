from facade_dspy.evaluation.sheet_score import score

def test_values_match_by_their_numbers_and_unlisted_fields_are_not_scored():
    gold = dict(
        pages=[23],
        articles=[
            dict(profile_id='A1', names=['Glass Holding'], edge_spacing='100–150 mm'),
            dict(profile_id='A2', names=['Gasket'], depth='5 mm'),  # the printed size: scored as constraint
        ],
    )
    run = dict(
        articles=[
            dict(profile_id='A1', printed_role='Glass holder', placements=[dict(edge_spacing='100-150 mm')]),
            dict(profile_id='A2', printed_role=None, depth='60 mm', constraint='5 mm', pages=[23]),
            dict(profile_id='B9', printed_role='Other', pages=[23]),
        ]
    )
    run['articles'][0]['pages'] = [23]
    report = score(gold, run)
    assert report['articles'] == dict(right=2, given=3, expected=2, precision=0.667, recall=1.0)
    fields = report['fields']
    assert (fields['names']['recall'], fields['edge_spacing']['recall'], fields['constraint']['recall']) == (
        0.5,
        1.0,
        1.0,
    )
    assert fields['quantity']['expected'] == 0 and report['relations'] == 'the sample lists no relations'

def test_a_name_matches_inside_the_printed_name_and_a_page_reference_is_not_a_value():
    gold = dict(pages=[22], articles=[dict(profile_id='J1', names=['Inner Gasket'], spacing='d')])
    run = dict(
        articles=[
            dict(
                profile_id='J1', printed_role='Inner gasket 9 mm', pages=[22], placements=[dict(spacing='d (see p10)')]
            )
        ]
    )
    fields = score(gold, run)['fields']
    assert (fields['names']['recall'], fields['spacing']['recall']) == (1.0, 1.0)
