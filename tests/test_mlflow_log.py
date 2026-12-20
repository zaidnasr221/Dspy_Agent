import json
import shutil
from pathlib import Path

import pytest

from cwc_catalogue.evaluation.mlflow_log import collect, find_run, log

GOLDEN = Path(__file__).resolve().parent / 'golden' / 'mx_toggle' / 'expected'

def _run(tmp_path):
    run = tmp_path / 'out' / 'abc123'
    shutil.copytree(GOLDEN, run / 'data')
    (run / 'cost_summary.json').write_text(json.dumps(dict(reported_cost_usd=1.5)), encoding='utf-8')
    usage = dict(input_tokens=100, output_tokens=20)
    (run / 'cost_ledger.json').write_text(json.dumps([dict(usage=usage), dict(usage=usage)]), encoding='utf-8')
    return run

def test_a_run_gives_its_counts_cost_and_score(tmp_path):
    run = _run(tmp_path)
    assert find_run(tmp_path / 'out') == run
    articles = json.loads((run / 'data' / 'article_db.json').read_text('utf-8'))['articles']
    gold = dict(pages=[22, 23], articles=[dict(profile_id=articles[0]['profile_id'], names=['x'])])
    params, metrics, tags, report = collect(run, gold)
    assert params['catalogue'] and tags['run_id'] == 'abc123'
    assert metrics['articles'] == len(articles) and metrics['cost_usd'] == 1.5
    assert (metrics['model_calls'], metrics['tokens.input'], metrics['tokens.output']) == (2, 200, 40)
    assert metrics['questions'] == sum(v for k, v in metrics.items() if k.startswith('questions.'))
    assert 'score.articles.recall' in metrics and report['articles']['expected'] == 1

def test_a_run_is_logged_to_mlflow(tmp_path, monkeypatch):
    mlflow = pytest.importorskip('mlflow')
    monkeypatch.setenv('MLFLOW_TRACKING_URI', f'sqlite:///{(tmp_path / "mlflow.db").as_posix()}')
    monkeypatch.chdir(tmp_path)  # the logged files go to ./mlruns
    run_id = log(_run(tmp_path).parent, experiment='test')
    logged = mlflow.get_run(run_id)
    assert logged.data.metrics['cost_usd'] == 1.5 and logged.data.tags['run_id'] == 'abc123'

def test_a_side_tool_folder_is_its_own_run_and_released_calls_are_no_calls(tmp_path):
    out = tmp_path / 'steps'
    shutil.copytree(GOLDEN, out / 'data')
    shutil.copytree(GOLDEN, out / 'run' / 'abc' / 'data')  # the run it worked on, mirrored
    usage = dict(input_tokens=10, output_tokens=5)
    ledger = [dict(usage=usage, reported_cost_usd=0.25), dict(status='settled', usage=None, reported_cost_usd=0)]
    (out / 'cost_ledger.json').write_text(json.dumps(ledger), encoding='utf-8')
    assert find_run(out) == out
    _, metrics, _, _ = collect(out)
    assert (metrics['cost_usd'], metrics['model_calls']) == (0.25, 1)

def test_the_stage_times_of_the_run_s_last_pass_are_logged(tmp_path):
    run = _run(tmp_path)
    other = run.parent / 'other99'
    (run.parent / 'pipeline.log').write_text(
        '\n'.join(
            [
                '2026-12-20T09:00:00+00:00 [pipeline] started',
                f'[source] acquired {run}',
                '[timing] local_index: 50.00s',
                '[timing] total: 60.00s (budget_stopped)',
                '2026-12-20T10:00:00+00:00 [pipeline] started',  # the same run again: this pass counts
                f'[source] acquired {run}',
                '[timing] local_index: 2.00s',
                '[timing] image_preparation: 1.50s',
                '[timing] image_preparation: 2.25s',  # one call per region: summed
                '[timing] total: 9.00s (processing_finished_with_coverage_report)',
                '2026-12-20T11:00:00+00:00 [pipeline] started',  # another PDF read into the same --out
                f'[source] acquired {other}',
                '[timing] total: 99.00s (indexed_only)',
            ]
        ),
        encoding='utf-8',
    )
    _, metrics, _, _ = collect(run)
    assert {k: v for k, v in metrics.items() if k.startswith('time.')} == {
        'time.passes': 2,
        'time.local_index': 2.0,
        'time.image_preparation': 3.75,
        'time.total': 9.0,
    }

def test_a_run_without_its_log_has_no_times(tmp_path):
    _, metrics, _, _ = collect(_run(tmp_path))
    assert not [k for k in metrics if k.startswith('time.')]

def test_times_are_found_from_a_snapshot_or_side_tool_folder_and_a_windows_path_never_from_another_run(tmp_path):
    from cwc_catalogue.evaluation.mlflow_log import timings

    out = tmp_path / 'out'
    (out / 'aaaa' / 'snapshots' / 's1').mkdir(parents=True)
    (out / 'aaaa' / 'field_mapping').mkdir()
    (out / 'bbbb').mkdir()
    (out / 'pipeline.log').write_text(
        '\n'.join(
            [
                'x [pipeline] started',
                r'[source] acquired C:\cat\out\aaaa',  # written on Windows
                '[timing] total: 10.00s (done)',
                'x [pipeline] started',
                '[source] acquired /other/out/cccc',  # another PDF, read last
                '[timing] total: 99.00s (done)',
            ]
        ),
        encoding='utf-8',
    )
    for folder in (out / 'aaaa', out / 'aaaa' / 'snapshots' / 's1', out / 'aaaa' / 'field_mapping'):
        assert timings(folder) == {'time.passes': 1, 'time.total': 10.0}, folder
    assert timings(out / 'bbbb') == {}  # no pass of its own: no times, never another run's
