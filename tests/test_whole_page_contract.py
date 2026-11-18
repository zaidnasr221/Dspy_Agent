from copy import deepcopy
from pathlib import Path
import pytest
from facade_dspy.whole_page import reader as pilot
from facade_dspy.backends import openai_api
from facade_dspy.core.storage import read, dump


def observation():
    return dict(
        details=[dict(id='joint', title='Joint', view_type='assembly_section_2d')],
        parts=[
            dict(
                id='c',
                label='Clip',
                article_id='CLIP-A',
                location='left',
                detail_id='joint',
                profile_role='cleat',
                article_type='piece',
                material='steel',
                finish='zinc',
                color='black',
                printed_evidence=dict(material='steel clip', finish='zinc finish', color='black color'),
            ),
            dict(
                id='h',
                label='Transom',
                article_id='BAR-B',
                location='centre',
                detail_id='joint',
                profile_role='transom',
                article_type='bar',
            ),
            dict(
                id='s',
                label='Screw',
                article_id='SCREW-C',
                location='through clip',
                detail_id='joint',
                profile_role='screw',
                article_type='piece',
            ),
        ],
        interfaces=[
            dict(
                source='c',
                target='h',
                relation='fixing',
                evidence='Screw through clip into transom',
                fastener='s',
                fastener_type='screw',
                passes_through=['c'],
                engages_in='h',
            ),
            dict(source='s', target='h', relation='contact', evidence='Touching outlines'),
        ],
        measurements=[
            dict(occurrence='c', field='depth', value=12, unit='mm', source_page=1, evidence='12 mm'),
            dict(
                occurrence='c',
                field='edge_spacing',
                value=50,
                unit='mm',
                source_page=1,
                evidence='50 mm offset 5 mm',
                edge_reference=dict(rail_end='x0', measured_from='dimension_line', offset=-5, offset_unit='mm'),
            ),
            dict(
                occurrence='c',
                field='spacing',
                value=100,
                unit='mm',
                source_page=1,
                evidence='max 100 mm',
                bound='maximum',
            ),
            dict(
                occurrence='c',
                field='quantity',
                value=2,
                unit=None,
                source_page=1,
                evidence='2 per joint',
                basis='joint',
            ),
            dict(occurrence='h', field='depth', value=60, unit='mm', source_page=1, evidence='60 mm'),
            dict(occurrence='h', field='spacing', value=200, unit='mm', source_page=1, evidence='200 mm'),
        ],
        lookups=[],
    )


class Backend:
    def __init__(self):
        self.calls = []

    def execute(self, task, prompt, schema, folder, heartbeat):
        self.calls.append(task)
        return dict(output=observation(), raw_response='fake receipt')


def test_whole_page_models_retain_the_required_printed_fields():
    obs = pilot.Observations.model_validate(observation()).model_dump()
    assert obs['parts'][0]['material'] == 'steel'
    assert obs['measurements'][1]['edge_reference']['offset'] == -5
    assert obs['interfaces'][0]['fastener'] == 's'


def test_whole_page_cli_exports_contract_and_resumes_without_calls(tmp_path, monkeypatch):
    from helpers.pipeline import pdf_file
    import sys

    pdf = pdf_file(tmp_path / 'source.pdf', pages=1)
    out = tmp_path / 'out'
    backend = Backend()
    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda *a, **k: backend)
    args = ['pilot', str(pdf), '--pages', '1', '--out', str(out), '--budget-usd', '1']
    monkeypatch.setattr(sys, 'argv', args)
    pilot.main()
    data = out / 'data'
    assert {p.name for p in data.iterdir()} == {
        'article_db.json',
        'article_table.json',
        'assembly_db.json',
        'questions.json',
        'review.json',
        'internal',
    }
    assert {
        'detail_outputs.json',
        'article_database.json',
        'assembly_database.json',
        'article_index.json',
        'details',
        'page-1',
        'article_occurrence_index.json',
    } <= {p.name for p in (data / 'internal').iterdir()}
    adb = read(data / 'article_db.json')
    parts = {a['profile_id']: a for a in adb['articles']}
    clip = parts['CLIP-A']
    assert clip['profile_role'] == 'cleat' and clip['article_type'] == 'piece'
    assert [clip[k]['value'] for k in ['depth', 'edge_spacing', 'spacing', 'quantity']] == [12, 45, 100, 2]
    assert clip['edge_spacing']['printed_value'] == 50 and clip['quantity']['per'] == 'joint'
    assert [clip[k]['value'] for k in ['material', 'finish', 'color']] == ['steel', 'zinc', 'black']
    assert parts['BAR-B']['spacing'] is None and parts['BAR-B']['other']['spacing']['value'] == 200
    rel = read(data / 'assembly_db.json')['assemblies'][0]
    assert rel['relation'] == 'fixed' and rel['fastener_assigned']['article_id'] == 'SCREW-C'
    assert (
        rel['fastener_assigned']['passes_through'] == ['CLIP-A'] and rel['fastener_assigned']['engages_in'] == 'BAR-B'
    )
    assert any('contact' in str(q) for q in read(data / 'questions.json'))
    from facade_dspy.catalogue.deliverables import review_view

    assert read(data / 'review.json') == review_view(adb, read(data / 'assembly_db.json'))
    before = list(backend.calls)
    monkeypatch.setattr(sys, 'argv', args + ['--resume'])
    pilot.main()
    assert backend.calls == before


def test_whole_page_changed_evidence_and_legacy_contract_refuse_calls(tmp_path):
    source = tmp_path / 'source'
    (source / 'images').mkdir(parents=True)
    image = source / 'images/p0001.png'
    image.write_bytes(b'first')
    backend = Backend()
    out = tmp_path / 'out'
    pilot.run_page(1, source, out, backend, {})
    before = list(backend.calls)
    image.write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed|stale'):
        pilot.run_page(1, source, out, backend, {})
    assert backend.calls == before
    legacy = tmp_path / 'legacy'
    dump(legacy / 'page-1/observations.json', observation())
    with pytest.raises(ValueError, match='legacy|stale'):
        pilot.run_page(1, source, legacy, backend, {})
    assert backend.calls == before


@pytest.mark.parametrize('unprinted_unit', ['cm', 'm'])
def test_unprinted_values_do_not_enter_database_or_dependency_index(tmp_path, unprinted_unit):
    from facade_dspy.whole_page.output import export_pages

    raw = observation()
    raw['measurements'][0]['value'] = 999
    raw['measurements'][4]['unit'] = unprinted_unit  # evidence says mm
    raw['parts'][0]['color'] = 'red'  # evidence says black
    result = dict(
        page=1,
        observations=pilot.Observations.model_validate(raw).model_dump(),
        resolution=dict(measurements=[], unresolved=[]),
    )
    adb, _ = export_pages('test', [result], tmp_path)
    clip = next(a for a in adb['articles'] if a['profile_id'] == 'CLIP-A')
    host = next(a for a in adb['articles'] if a['profile_id'] == 'BAR-B')
    assert clip['depth'] is None and clip['color'] is None and host['depth'] is None
    index = read(tmp_path / 'data/internal/article_index.json')
    assert not index.get('CLIP-A', {}).get('properties', {}).get('depth')


def test_dependency_integer_fact_matches_typed_float_without_inventing_data(tmp_path):
    source = tmp_path / 'source'
    (source / 'images').mkdir(parents=True)
    for page in (1, 2):
        (source / f'images/p{page:04}.png').write_bytes(b'fixture')

    class Dependencies(Backend):
        def execute(self, task, prompt, schema, folder, heartbeat):
            self.calls.append(schema['title'])
            raw = observation()
            raw['lookups'] = [dict(article_id='BAR-B', field='depth', question='printed profile depth')]
            raw['measurements'] = [
                m for m in raw['measurements'] if not (m['occurrence'] == 'h' and m['field'] == 'depth')
            ]
            answer = (
                dict(
                    measurements=[
                        dict(occurrence='h', field='depth', value=60, unit='mm', source_page=2, evidence='60 mm')
                    ],
                    unresolved=[],
                )
                if schema['title'] == 'Resolution'
                else raw
            )
            return dict(output=answer, raw_response='fake')

    index = {'BAR-B': dict(properties=dict(depth=[dict(value=60, unit='mm', page=2, portable=True)]))}
    result = pilot.run_page(1, source, tmp_path / 'out', Dependencies(), index)
    assert result['resolution']['measurements'][0]['value'] == 60
    assert result['resolution']['measurements'][0]['source_page'] == 2


def test_supported_fixing_with_unknown_path_is_kept_with_question(tmp_path):
    from facade_dspy.whole_page.output import export_pages

    raw = observation()
    raw['interfaces'][0]['engages_in'] = None
    result = dict(
        page=1,
        observations=pilot.Observations.model_validate(raw).model_dump(),
        resolution=dict(measurements=[], unresolved=[]),
    )
    _, sdb = export_pages('test', [result], tmp_path)
    assert sdb['assemblies'][0]['relation'] == 'fixed'
    assert sdb['assemblies'][0]['fastener_assigned']['engages_in'] is None
    assert any('engagement' in q['message'] for q in read(tmp_path / 'data/questions.json'))


def test_single_profile_view_keeps_articles_but_no_assemblies(tmp_path):
    from facade_dspy.whole_page.output import export_pages

    raw = observation()
    raw['details'][0]['view_type'] = 'profile_2d'
    result = dict(
        page=1,
        observations=pilot.Observations.model_validate(raw).model_dump(),
        resolution=dict(measurements=[], unresolved=[]),
    )
    adb, sdb = export_pages('test', [result], tmp_path)
    assert adb['articles'] and not sdb['assemblies']
    assert any('view' in q['message'] for q in read(tmp_path / 'data/questions.json'))


def test_failed_resume_preserves_published_databases(tmp_path, monkeypatch):
    from helpers.pipeline import pdf_file
    import sys

    pdf = pdf_file(tmp_path / 'source.pdf', pages=1)
    out = tmp_path / 'out'
    backend = Backend()
    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda *a, **k: backend)
    args = ['pilot', str(pdf), '--pages', '1', '--out', str(out), '--budget-usd', '1']
    monkeypatch.setattr(sys, 'argv', args)
    pilot.main()
    original = (out / 'data/article_db.json').read_bytes()
    before = list(backend.calls)
    index = tmp_path / 'new_index.json'
    dump(index, {'changed': dict(properties={})})
    monkeypatch.setattr(sys, 'argv', args + ['--resume', '--index', str(index)])
    with pytest.raises(SystemExit):
        pilot.main()
    assert backend.calls == before and (out / 'data/article_db.json').read_bytes() == original


def test_unsigned_quote_does_not_support_negative_quantity(tmp_path):
    from facade_dspy.whole_page.output import export_pages

    raw = observation()
    raw['measurements'][3]['value'] = -2
    result = dict(
        page=1,
        observations=pilot.Observations.model_validate(raw).model_dump(),
        resolution=dict(measurements=[], unresolved=[]),
    )
    adb, _ = export_pages('test', [result], tmp_path)
    assert next(a for a in adb['articles'] if a['profile_id'] == 'CLIP-A')['quantity'] is None


def test_qualified_dimensions_preserve_index_semantics_and_are_not_global_facts(tmp_path):
    from facade_dspy.whole_page.output import export_pages

    raw = observation()
    raw['measurements'][0].update(bound='maximum', condition='at left end', evidence='max 12 mm at left end')
    result = dict(
        page=1,
        observations=pilot.Observations.model_validate(raw).model_dump(),
        resolution=dict(measurements=[], unresolved=[]),
    )
    export_pages('test', [result], tmp_path)
    index = read(tmp_path / 'data/internal/article_index.json')
    fact = index['CLIP-A']['properties']['depth'][0]
    assert fact['bound'] == 'maximum' and fact['condition'] == 'at left end' and not fact['portable']
    obs = pilot.Observations.model_validate(raw)
    obs.lookups = [pilot.Lookup(article_id='CLIP-A', field='depth', question='depth')]
    assert pilot.find_dependencies(obs, index, 2) == {}


@pytest.mark.parametrize('bound,accepted', [(None, False), ('maximum', True)])
def test_dependency_bound_cannot_turn_into_exact_value(tmp_path, bound, accepted):
    source = tmp_path / 'source'
    (source / 'images').mkdir(parents=True)
    for page in (1, 2):
        (source / f'images/p{page:04}.png').write_bytes(b'fixture')

    class Dependencies(Backend):
        def execute(self, task, prompt, schema, folder, heartbeat):
            raw = observation()
            raw['lookups'] = [dict(article_id='BAR-B', field='depth', question='depth')]
            answer = (
                dict(
                    measurements=[
                        dict(
                            occurrence='h',
                            field='depth',
                            value=60,
                            unit='mm',
                            source_page=2,
                            evidence='max 60 mm',
                            bound=bound,
                        )
                    ],
                    unresolved=[],
                )
                if schema['title'] == 'Resolution'
                else raw
            )
            return dict(output=answer, raw_response='fake')

    index = {
        'BAR-B': dict(
            properties=dict(depth=[dict(value=60, unit='mm', page=2, portable=True, bound='maximum', condition=None)])
        )
    }
    deps = pilot.find_dependencies(
        pilot.Observations.model_validate(
            dict(observation(), lookups=[dict(article_id='BAR-B', field='depth', question='depth')])
        ),
        index,
        1,
    )
    assert deps['BAR-B']['depth'][0]['bound'] == 'maximum'
    result = pilot.run_page(1, source, tmp_path / 'out', Dependencies(), index)
    if accepted:
        assert result['resolution']['measurements'][0]['bound'] == 'maximum'
    else:
        assert result['resolution']['measurements'] == [] and result['resolution']['unresolved']


def test_subset_resume_keeps_all_completed_pages(tmp_path, monkeypatch):
    from helpers.pipeline import pdf_file
    import sys

    class Pages(Backend):
        def execute(self, task, prompt, schema, folder, heartbeat):
            self.calls.append(task)
            page = read(folder / 'inputs.json')['page']
            raw = observation()
            for part in raw['parts']:
                part['article_id'] += f'-P{page}'
            for m in raw['measurements']:
                m['source_page'] = page
            return dict(output=raw, raw_response='fake')

    pdf = pdf_file(tmp_path / 'source.pdf', pages=2)
    out = tmp_path / 'out'
    backend = Pages()
    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda *a, **k: backend)

    def args(pages):
        return ['pilot', str(pdf), '--pages', *map(str, pages), '--out', str(out), '--budget-usd', '1']

    monkeypatch.setattr(sys, 'argv', args([1, 2]))
    pilot.main()
    before = (out / 'data/article_db.json').read_bytes()
    calls = list(backend.calls)
    monkeypatch.setattr(sys, 'argv', args([2]) + ['--resume'])
    pilot.main()
    assert backend.calls == calls and (out / 'data/article_db.json').read_bytes() == before


def test_dependency_numeric_ranges_keep_exact_endpoints():
    assert pilot.same_value([5.0, 7.0], [5, 7])
    assert not pilot.same_value([5.0, 7.0], [5, 8])
