"""Log finished runs to MLflow, to compare them in its UI: what was read, its score, its cost.

    pip install mlflow
    python -m cwc_catalogue.evaluation.mlflow_log <run folder> [<run folder> ...] [--ground-truth <sample.json>]
    mlflow ui --backend-store-uri sqlite:///mlflow.db     # then open http://127.0.0.1:5000

A run folder is the folder given to --out (its latest run is taken) or the run itself. Nothing is read again and no
model is called: the published files, the cost ledger and, with --ground-truth, the score against the engineer's
sample are logged, and how long each stage took (time.*, from the pipeline.log of the --out folder). The MLflow
store is ./mlflow.db (files in ./mlruns) unless MLFLOW_TRACKING_URI says otherwise.
Runs go to the experiment cwc_catalogue (--experiment to choose another).
"""

import argparse
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

from cwc_catalogue.evaluation.sheet_score import find_run, score
from cwc_catalogue.contracts.published_schema import Article

# the published article's values (contracts/published_schema.py): how many articles print each
MAIN = tuple(f for f in Article.model_fields if f not in ('profile_id', 'placements', 'other', 'pages'))

def _relations(data):
    return _read(data / 'relation_db.json')

TIMING = re.compile(r'^\[timing\] ([\w.]+): ([\d.]+)s')

def timings(run):
    """{time.<stage>: seconds} of the run's last pass, from the pipeline.log of its --out folder (one line per stage
    call, '[timing] <stage>: <n>s'). A stage called once per region (image_preparation, region_extraction) is the sum
    of its calls, so with several workers it can be longer than the run itself; time.total is the run's own time."""
    log = next(
        (folder / 'pipeline.log' for folder in [run, *run.parents[:3]] if (folder / 'pipeline.log').is_file()), None
    )
    if log is None:
        return {}
    passes, current = [], None
    for line in log.read_text(encoding='utf-8', errors='replace').splitlines():
        if '[pipeline] started' in line:
            current = dict(lines=[], acquired=None)
            passes.append(current)
        elif current is not None:
            if line.startswith('[source] acquired'):
                current['acquired'] = line.split('acquired', 1)[1].strip()
            current['lines'].append(line)
    # the passes of this run (an --out folder may hold the runs of several PDFs): the folder named in '[source]
    # acquired', also written on another system ('C:\\out\\<run>'); a snapshot or a side tool's folder is under it
    names = {run.name, *(folder.name for folder in run.parents[:3])}
    ours = [p for p in passes if p['acquired'] and re.split(r'[\\/]', p['acquired'].rstrip('\\/'))[-1] in names]
    if not ours:
        return {}
    found = {'time.passes': len(ours)}  # more than one: the run was resumed, its times are the last pass's
    for line in ours[-1]['lines']:
        if match := TIMING.match(line):
            key = 'time.' + match[1]
            found[key] = round(found.get(key, 0.0) + float(match[2]), 2)
    return found

DELIVERABLES = ('article_db', 'relation_db', 'questions', 'references')

def _read(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

def collect(run, gold=None):
    """(params, metrics, tags) of one run; plain dicts, so they can be checked without MLflow."""
    data = run / 'data'
    article_db = _read(data / 'article_db.json')
    articles = article_db['articles']
    details = (_relations(data) or {}).get('details', [])
    assemblies = [relation for detail in details for relation in detail['relations']]
    questions = _read(data / 'questions.json') or []
    coverage = _read(run / 'coverage.json') or {}
    model = _read(run / 'model_selection.json') or {}
    pages = coverage.get('complete_proposal_pages') or []
    params = dict(
        catalogue=article_db.get('catalogue'),
        backend=model.get('backend'),
        model=model.get('model'),
        pages=','.join(map(str, pages))[:250],
        status=coverage.get('status'),
    )
    metrics = dict(articles=len(articles), assemblies=len(assemblies), questions=len(questions), pages=len(pages))
    metrics['angles'] = sum(len(d['assembly_constraint_angle']) for d in details)
    for field in MAIN:  # how many articles print a value for each main field
        metrics[f'filled.{field}'] = sum(a.get(field) is not None for a in articles)
    for category, count in Counter(q.get('category') for q in questions).items():
        metrics[f'questions.{category}'] = count
    for relation, count in Counter(a['relation'].split(':')[0] for a in assemblies).items():
        metrics[f'relations.{relation}'] = count
    ledger = _read(run / 'cost_ledger.json') or []
    cost = _read(run / 'cost_summary.json') or {}
    metrics['cost_usd'] = cost.get('reported_cost_usd') or sum(e.get('reported_cost_usd') or 0 for e in ledger)
    usage = [e.get('usage') or {} for e in ledger]
    # a call released before generation (a rejected or unsent request) was no model call
    metrics['model_calls'] = sum(
        bool(e.get('usage') or e.get('unverified') or e.get('status') == 'reserved') for e in ledger
    )
    metrics['tokens.input'] = sum(u.get('input_tokens') or 0 for u in usage)
    metrics['tokens.output'] = sum(u.get('output_tokens') or 0 for u in usage)
    metrics.update(timings(run))
    report = None
    if gold is not None:
        report = score(gold, article_db, _relations(data))
        for name, part in [('articles', report['articles']), *report['fields'].items()]:
            for kind in ('precision', 'recall'):
                if part[kind] is not None:
                    metrics[f'score.{name}.{kind}'] = part[kind]
    tags = dict(run_folder=str(run), run_id=run.name)
    return {k: v for k, v in params.items() if v is not None}, metrics, tags, report

def _commit():
    try:
        done = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True, check=True)
        return done.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None

def log(folder, gold=None, experiment='cwc_catalogue', name=None):
    try:
        import mlflow
    except ImportError:
        raise SystemExit('MLflow is not installed: pip install mlflow') from None
    run = find_run(folder)
    params, metrics, tags, report = collect(run, gold)
    commit = _commit()
    if commit:
        tags['git_commit'] = commit
    mlflow.set_tracking_uri(os.environ.get('MLFLOW_TRACKING_URI') or 'sqlite:///mlflow.db')
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=name or Path(folder).name) as active:
        mlflow.log_params(params)
        mlflow.log_metrics(metrics)
        mlflow.set_tags(tags)
        for deliverable in DELIVERABLES:
            path = run / 'data' / f'{deliverable}.json'
            if path.exists():
                mlflow.log_artifact(str(path), artifact_path='data')
        for extra in ('cost_summary.json', 'coverage.json'):
            if (run / extra).exists():
                mlflow.log_artifact(str(run / extra))
        if report is not None:
            mlflow.log_dict(report, 'score.json')
        return active.info.run_id

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('folders', nargs='+', help='run folders (the --out folder or the run itself)')
    parser.add_argument('--ground-truth', help="the engineer's sample, to log the score")
    parser.add_argument('--experiment', default='cwc_catalogue')
    args = parser.parse_args(argv)
    gold = json.loads(Path(args.ground_truth).read_text(encoding='utf-8')) if args.ground_truth else None
    for folder in args.folders:
        print(Path(folder).name, '->', log(folder, gold, args.experiment))

if __name__ == '__main__':
    main()
