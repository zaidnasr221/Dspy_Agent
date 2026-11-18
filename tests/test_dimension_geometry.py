from facade_dspy.document.dimension_geometry import dimension_bars, profile_owners


def test_dimension_bar_rejoins_around_printed_value():
    strokes = [[(0.2, 0.29, 0.1), (0.32, 0.5, 0.1), (0.1, 0.2, 0.1)], []]
    assert list(dimension_bars([0.29, 0.09, 0.32, 0.11], strokes)) == [(0, 0.2, 0.5, 0.1)]


def test_profile_depth_rejects_glazing_cavity_with_matching_contour():
    contours = [[(0.3, 0.55, 0.5)], []]
    profile = dict(id='sash', detail_id='section', bbox=[0.3, 0.5, 0.55, 0.56])
    front_pane = dict(detail_id='section', bbox=[0.26, 0.38, 0.28, 0.7])
    rear_pane = dict(detail_id='section', bbox=[0.55, 0.38, 0.57, 0.7])

    assert list(profile_owners(0, 0.3, 0.55, 0.2, contours, [profile], [front_pane]))[0][0] == 'sash'
    assert not list(profile_owners(0, 0.3, 0.55, 0.2, contours, [profile], [front_pane, rear_pane]))
