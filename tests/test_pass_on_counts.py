"""A count printed for unnumbered points ('for each side minimum 2 fixation points') belongs to the numbered
pieces set out at those points in the same detail. Any catalogue."""

from collections import defaultdict

import pytest

from cwc_catalogue.postprocess.catalogue_databases import _pass_on_counts

def node(ident, detail, article=None, kind='fixation_point', label='fixation point'):
    return dict(canonical_id=ident, canonical_detail_id=detail, article_id=article, kind=kind, label=label)

def fact(subject, prop, value, **extra):
    return dict(canonical_subject_id=subject, property=prop, value=value, **extra)

def test_a_count_for_unnumbered_points_goes_to_the_pieces_set_out_at_them():
    nodes = {
        n['canonical_id']: n
        for n in (
            node('point', 'd1'),
            node('piece', 'd1', 'X1'),  # set out by a spacing: placed at the points
            node('channel', 'd1', 'X2'),  # laid along the rail: no spacing
            node('other_detail_piece', 'd2', 'X3'),
        )
    }
    by_subject = defaultdict(list)
    for f in (
        fact('point', 'quantity', 2.0, bound='minimum', per='side'),
        fact('piece', 'spacing', 'd'),
        fact('other_detail_piece', 'edge_spacing', 100.0),
    ):
        by_subject[f['canonical_subject_id']].append(f)
    _pass_on_counts(by_subject, nodes)
    [count] = [f for f in by_subject['piece'] if f['property'] == 'quantity']
    assert (count['value'], count['bound'], count['per'], count['passed_on_from']) == (2.0, 'minimum', 'side', 'point')
    assert not by_subject['channel'] and len(by_subject['other_detail_piece']) == 1

def test_a_plain_count_or_a_count_on_a_numbered_part_stays_where_it_is():
    nodes = {n['canonical_id']: n for n in (node('point', 'd1'), node('piece', 'd1', 'X1'), node('part', 'd1', 'X2'))}
    by_subject = defaultdict(list)
    for f in (
        fact('point', 'quantity', 4.0),  # no 'per': a count of the points themselves
        fact('part', 'quantity', 2.0, per='side'),  # already on a numbered part
        fact('piece', 'spacing', 'd'),
    ):
        by_subject[f['canonical_subject_id']].append(f)
    _pass_on_counts(by_subject, nodes)
    assert [f['property'] for f in by_subject['piece']] == ['spacing']

def test_a_piece_with_a_count_of_its_own_keeps_only_its_own():
    nodes = {n['canonical_id']: n for n in (node('point', 'd1'), node('piece', 'd1', 'X1'))}
    by_subject = defaultdict(list)
    for f in (
        fact('point', 'quantity', 2.0, bound='minimum', per='side'),
        fact('piece', 'spacing', 'd'),
        fact('piece', 'quantity', 3.0, per='panel'),  # printed for the piece itself
    ):
        by_subject[f['canonical_subject_id']].append(f)
    _pass_on_counts(by_subject, nodes)
    assert [f['value'] for f in by_subject['piece'] if f['property'] == 'quantity'] == [3.0]

@pytest.mark.parametrize(
    ('kind', 'label', 'passed'),
    [('screw', 'screw 5.5 x 25', False), ('connector', 'Connector', False), ('point', 'Fixing point', True)],
)
def test_only_the_count_of_fixation_points_is_passed_on(kind, label, passed):
    """'4 screws per cleat' counts the screws, not the toggles set out on the same drawing."""
    nodes = {n['canonical_id']: n for n in (node('counted', 'd1', kind=kind, label=label), node('piece', 'd1', 'X1'))}
    by_subject = defaultdict(list)
    for f in (fact('counted', 'quantity', 4.0, per='cleat'), fact('piece', 'spacing', 300.0)):
        by_subject[f['canonical_subject_id']].append(f)
    _pass_on_counts(by_subject, nodes)
    assert any(f['property'] == 'quantity' for f in by_subject['piece']) is passed
