import json
import shutil
from pathlib import Path

import pytest

from facade_dspy.evaluation.mlflow_log import collect, find_run, log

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
