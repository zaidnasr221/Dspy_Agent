"""Regression tests for the critical findings of the full code audit (any catalogue)."""

from copy import deepcopy

import pytest

from facade_dspy.catalogue import assembly, deliverables
from facade_dspy.contracts.schema import validate_output
from facade_dspy.knowledge import rules
from facade_dspy.output.export import tidy_questions
from helpers.contracts import detail


def test_questions_naming_different_articles_are_all_kept_and_identical_ones_once():
    def question(profile_id):
        return dict(
            category='piece_layout_missing_rail',
            message='no rail recorded on piece_layout page',
            profile_id=profile_id,
            provenance={'pdf_page': 23},
        )

    kept, _ = tidy_questions([question('LA024'), question('LA027'), question(None), question('LA024')])
    assert [q['profile_id'] for q in kept] == ['LA024', 'LA027', None]


def test_the_head_word_of_a_printed_description_decides_its_class():
    cases = {
        'Transom gasket': 'gasket',
        'Screw for mullion': 'screw',
        'Mullion 50 x 150': 'mullion',
        'Connector as per transom': 'cleat',
        'Gasket roller': None,
        'Pair of gasket scissors': None,
        'secondary sealant of the IGU': None,
        'Glass pane': 'glass',
        'Mullion profile': 'mullion',
        'Insulated glass unit': 'glass',
        'IGU insert': None,
        'Mullion MT-50': 'mullion',
        'Gasket EPDM': 'gasket',
        'Mullion type A': 'mullion',
        'Cover cap AL.024': 'cover_cap',
        'TRANSOM GASKET': 'gasket',
    }
    assert {text: rules.head_class(text) for text in cases} == cases


def test_family_prefers_a_known_role_and_otherwise_reads_the_head_word():
    assert rules.family(dict(profile_role='mullion', label='Gasket roller')) == 'mullion'
    assert rules.family(dict(kind='tool', label='Tool for EM070 connector')) is None


def _two_readings(change):
    first = validate_output(detail())
    second = deepcopy(first)
    second.update(page=2, detail_id='d2', assembly_database=[])
    change(second['article_database'][1])
    pid = first['article_database'][1]['profile_id']
    [article] = [a for a in deliverables.build('test', [first, second])[0]['articles'] if a['profile_id'] == pid]
    return first['article_database'][1], article


def test_different_printed_types_are_a_conflict_and_no_type_is_chosen():
    read, article = _two_readings(
        lambda row: row.update(article_type='parameter' if row['article_type'] != 'parameter' else 'piece')
    )
    assert read['article_type'] and article['article_type'] is None
    assert [c for c in article['conflicts'] if c.startswith('article_type:')]


def test_a_role_tie_without_printed_support_is_a_conflict_and_no_role_is_chosen():
    read, article = _two_readings(
        lambda row: row.update(profile_role='toggle' if row['profile_role'] != 'toggle' else 'clip')
    )
    assert article['profile_role'] == 'other'
    assert [c for c in article['conflicts'] if c.startswith('profile_role:')]
    assert 'profile_role' in article['missing_information']
    assert article['role_clarification'].startswith('readings disagree (')


def _limit(value, bound, unit='mm', rail='top edge', end='x0', page=3):
    return dict(
        value=value,
        unit=unit,
        bound=bound,
        rail=rail,
        edge_reference=dict(rail_end=end),
        canonical_subject_id='s1',
        provenance=dict(pdf_page=page, bbox=None),
        evidence=f'{bound} {value} {unit}',
    )


def test_a_minimum_and_a_maximum_in_different_units_are_one_range_in_mm():
    [merged] = assembly._merge_bounds([_limit(100, 'minimum'), _limit(15, 'maximum', unit='cm')])
    assert (merged['value'], merged['unit'], merged['bound']) == ([100.0, 150.0], 'mm', 'interval')
    assert len(merged['equivalent_evidence']) == 2


def test_installation_values_at_different_places_are_not_a_conflict_and_keep_their_evidence():
    facts = assembly._merge_bounds(
        [_limit(100, 'minimum'), _limit(150, 'maximum'), _limit(100, 'minimum', rail='left vertical edge')]
    )
    chosen, conflicts = assembly._pick(facts, {'s1'}, 'edge_spacing')
    assert chosen['value'] == [100, 150] and conflicts == []
    assert [ref['text'] for ref in chosen['equivalent_evidence']] == ['minimum 100 mm', 'maximum 150 mm']
    # The same place printed twice with different values is still a conflict.
    _, conflicts = assembly._pick([_limit(100, 'exact'), _limit(120, 'exact', page=4)], {'s1'}, 'edge_spacing')
    assert len(conflicts) == 1


def test_an_absolute_corrected_edge_value_is_flagged_in_the_article_table_row():
    from facade_dspy.output import article_table

    row = dict(edge_spacing=dict(x0=None, x1=None), conflicts=[])
    fact = dict(
        value=10,
        unit='mm',
        bound='exact',
        edge_reference=dict(rail_end='x0', measured_from='dimension_line', offset=-30),
        provenance=dict(pdf_page=3),
    )
    article_table._edges(row, [fact])
    assert row['edge_spacing']['x0'] == [20.0, 20.0] and row['edge_spacing_abs_corrected'] == ['x0']
    plain = dict(edge_spacing=dict(x0=None, x1=None), conflicts=[])
    article_table._edges(plain, [dict(fact, edge_reference=dict(rail_end='x0'))])
    assert 'edge_spacing_abs_corrected' not in plain


def test_a_value_printed_for_another_condition_is_kept_under_its_place():
    from facade_dspy.contracts.schema import Value

    def count(value, condition, per='panel'):
        return dict(
            value=value,
            bound='exact',
            per=per,
            condition=condition,
            canonical_subject_id='s1',
            provenance=dict(pdf_page=25, bbox=None),
            evidence=f'{value} per {per}',
        )

    facts = [count(2, 'DOUBLE GLAZING'), count(4, 'SINGLE GLAZING'), count(2, 'TRIPLE GLAZING')]
    chosen, conflicts = assembly._pick(facts, {'s1'}, 'quantity')
    others = assembly._other_places(facts, chosen, 'quantity')
    assert chosen['value'] == 2 and conflicts == []
    assert list(others) == ['quantity (SINGLE GLAZING; per panel)']
    Value.model_validate(assembly._value(others['quantity (SINGLE GLAZING; per panel)']))


def test_the_catalogue_unit_note_may_print_a_plural_or_either_spelling():
    from facade_dspy.catalogue.edge_spacing import catalogue_unit

    assert catalogue_unit({1: 'All dimensions in inches'}) == ('inch', 1)
    assert catalogue_unit({2: 'all dimensions are in millimetres'}) == ('millimetre', 2)
    assert catalogue_unit({1: 'dimensions in metres'}) == ('metre', 1)
    assert catalogue_unit({1: 'no note'}) == ('mm', None)


def test_a_bare_in_followed_by_a_word_is_not_an_inch_size():
    import re

    from facade_dspy.catalogue.articles import SIZE_VALUE, size_mm

    def sizes(text):
        return [size_mm(n, u) for n, u in re.findall(SIZE_VALUE, text, re.I)]

    assert sizes('2 in each panel') == []
    assert sizes('2 in x 3 in') == [50.8, 76.2]
    assert sizes('4 inches') == [101.6]
    assert sizes('25 mm in frame') == [25.0]


def test_toggling_relation_feedback_keeps_a_paid_verification(tmp_path):
    from types import SimpleNamespace

    from facade_dspy.core.queue import WorkQueue
    from facade_dspy.pipeline.agent import FacadeExtractionAgent

    queue = WorkQueue(tmp_path / 'work')
    source = tmp_path / 'region.json'
    source.write_text('{}', encoding='utf-8')
    base = {'review_status': 'model_check_not_human_approval'}
    queue.register('u:relation_check', 'relationship_verification', 'u', [source], [], base)
    agent = SimpleNamespace(queue=queue)
    feedback = dict(base, relation_feedback=True)

    def setting(params):
        return FacadeExtractionAgent._kept_feedback_setting(agent, 'u:relation_check', params, [source], [])

    assert setting(feedback) == feedback  # not run yet: the new setting applies
    queue.run('u:relation_check', lambda spec: {'outputs': []})
    assert setting(feedback) == base  # paid and completed: the flag alone does not reopen it
    queue.register('u:relation_check', 'relationship_verification', 'u', [source], [], base)
    assert queue.status('u:relation_check') == 'completed'
    other = dict(base, review_status='changed')
    assert setting(other) == other  # any other change still counts
    source.write_text('{"read": "again"}', encoding='utf-8')
    assert setting(feedback) == feedback  # verified again anyway: it takes the new setting


def test_a_restart_after_a_hard_kill_recovers_a_job_left_running(tmp_path):
    from facade_dspy.core.queue import WorkQueue

    queue = WorkQueue(tmp_path / 'work')
    queue.register('job', 'test', 'job', [], [])
    # What a hard kill leaves on disk: the job and its attempt still 'running'.
    queue.jobs['job'].update(status='running', attempts=[dict(ordinal=1, status='running', started_at='t')])
    queue._save()
    again = WorkQueue(tmp_path / 'work')  # the next run
    again.register('job', 'test', 'job', [], [])  # same spec: no error while it is still marked running
    assert again.recover() == 1
    on_disk = WorkQueue(tmp_path / 'work')
    assert on_disk.status('job') == 'failed'
    assert on_disk.last_attempt('job')['status'] == 'interrupted'  # so the agent retries it


def test_no_reservation_is_left_reserved_for_good(tmp_path):
    from facade_dspy.backends.budget import Budget

    budget = Budget(tmp_path, cap=1.0, reserve=0.2)
    lost = budget.reserve('a', dict(backend='test'))  # its process is killed before the call is settled
    paid = budget.reserve('b', dict(backend='test'))
    budget.settle(paid, dict(total_cost_usd=0.1))
    again = Budget(tmp_path, cap=1.0, reserve=0.2)
    assert again.recover_in_flight() == 1
    again.mark_sent_without_reply(paid, 'already settled: no change')
    again.release_unverified()
    rows, spent, held = again.state()
    assert held == 0 and spent == 0.1
    assert next(r for r in rows if r['attempt_id'] == lost)['unverified'] is True


@pytest.mark.parametrize('failure', [KeyboardInterrupt, ValueError])
def test_an_api_call_interrupted_after_sending_holds_its_reservation_as_unverified(tmp_path, monkeypatch, failure):
    import io
    import json

    from facade_dspy.backends import anthropic_api
    from facade_dspy.backends.anthropic_api import AnthropicMessages
    from facade_dspy.backends.budget import Budget
    from facade_dspy.core.storage import read

    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    api = AnthropicMessages(tmp_path, Budget(tmp_path, 5, 0.5), 'claude-sonnet-5-5')

    def urlopen(req, timeout):
        if req.full_url.endswith('/count_tokens'):
            return io.BytesIO(json.dumps({'input_tokens': 1000}).encode())
        raise failure('stopped while waiting')

    monkeypatch.setattr(anthropic_api, 'urlopen', urlopen)
    folder = tmp_path / 'inputs'
    folder.mkdir()
    (folder / 'scope.json').write_text('{}', encoding='utf-8')
    with pytest.raises(failure):
        api.execute('extraction', 'read', {}, folder, lambda: None)
    assert read(tmp_path / 'cost_ledger.json')[0]['outcome'] == 'sent_without_reply'


def test_a_place_part_that_was_not_read_matches_any_so_the_conflict_stays():
    facts = [_limit(100, 'exact'), _limit(120, 'exact', rail=None)]
    chosen, conflicts = assembly._pick(facts, {'s1'}, 'edge_spacing')
    assert len(conflicts) == 1 and assembly._other_places(facts, chosen, 'edge_spacing') == {}


def test_a_limit_read_twice_in_two_units_is_one_limit_of_the_range():
    facts = assembly._merge_bounds(
        [_limit(100, 'minimum'), _limit(10, 'minimum', unit='cm'), _limit(150, 'maximum', rail='Top  Edge')]
    )
    assert len(facts) == 1 and facts[0]['value'] == [100, 150] and len(facts[0]['equivalent_evidence']) == 3


def test_a_change_that_cannot_be_saved_is_not_kept_and_the_job_fails_cleanly(tmp_path):
    from pathlib import Path

    from facade_dspy.core.queue import WorkQueue

    queue = WorkQueue(tmp_path / 'work')
    queue.register('a', 'test', 'a', [], [])
    queue.register('b', 'test', 'b', [], [])
    queue.run('a', lambda spec: {'outputs': [], 'folder': Path('x')})  # kept as text, never breaks the store
    assert WorkQueue(tmp_path / 'work').last_attempt('a')['result']['folder'] == 'x'

    def mutate(spec):
        spec['params']['changed'] = True  # the handler's copy only
        return {'outputs': [], 'cost': float('nan')}  # NaN cannot be stored, even as text

    with pytest.raises(ValueError):
        queue.run('b', mutate)
    on_disk = WorkQueue(tmp_path / 'work')
    assert on_disk.status('b') == 'failed' and on_disk.spec('b')['params'] == {}  # never left running
    queue.register('c', 'test', 'c', [], [])  # the store still saves: the bad value was not kept
    queue.run('c', lambda spec: {'outputs': []})
    assert WorkQueue(tmp_path / 'work').status('c') == 'completed'
