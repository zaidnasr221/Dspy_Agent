from facade_dspy.evaluation.sheet_score import score


def test_values_match_by_their_numbers_and_unlisted_fields_are_not_scored():
    gold = dict(
        pages=[23],
        articles=[
            dict(profile_id='A1', names=['Glass Holding'], article_type='piece', edge_spacing='100–150 mm'),
            dict(profile_id='A2', names=['Gasket'], article_type='parameter', depth='5 mm'),
        ],
    )
    run = dict(
        articles=[
            dict(
                profile_id='A1', name='Glass holder', article_type='piece', placements=[dict(edge_spacing='100-150 mm')]
            ),
            dict(profile_id='A2', name=None, article_type='bar', constraint='5 mm', pages=[23]),
            dict(profile_id='B9', name='Other', pages=[23]),
        ]
    )
    run['articles'][0]['pages'] = [23]
    report = score(gold, run)
    assert report['articles'] == dict(right=2, given=3, expected=2, precision=0.667, recall=1.0)
    fields = report['fields']
    assert (fields['names']['recall'], fields['edge_spacing']['recall'], fields['depth']['recall']) == (0.5, 1.0, 1.0)
    assert fields['article_type'] == dict(right=1, given=2, expected=2, precision=0.5, recall=0.5)
    assert fields['quantity']['expected'] == 0 and report['relations'] == 'the sample lists no relations'


def test_a_name_matches_inside_the_printed_name_and_a_page_reference_is_not_a_value():
    gold = dict(pages=[22], articles=[dict(profile_id='J1', names=['Inner Gasket'], spacing='d')])
    run = dict(articles=[dict(profile_id='J1', name='Inner gasket 9 mm', pages=[22], placements=[dict(spacing='d (see p10)')])])
    fields = score(gold, run)['fields']
    assert (fields['names']['recall'], fields['spacing']['recall']) == (1.0, 1.0)
