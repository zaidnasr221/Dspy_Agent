"""Accuracy scoring against explicitly labeled, synthetic ground truth."""

import json
import subprocess
import sys
import pytest
from helpers.benchmark import inputs
from facade_dspy.evaluation.compare_batch import page_records

def test_benchmark_scores_each_metric_independently_of_model_local_ids():
    from facade_dspy.evaluation.benchmark import evaluate

    truth, prediction = inputs()
    value = prediction['extraction']
    value['nodes'][0]['id'] = 'other-local-id'
    value['relations'][0]['source'] = 'other-local-id'
    value['measurements'][0]['subject'] = 'other-local-id'
    perfect = evaluate(truth, [prediction])
    assert all(score['f1'] == 1 for score in perfect['metrics'].values())

    value['measurements'][0].update(value=53, unit='cm')
    value['tables'][0]['rows'][0]['cells'][1] = '53'
    relation = value['relations'][0]
    relation['source'], relation['target'] = relation['target'], relation['source']
    metrics = evaluate(truth, [prediction])['metrics']
    assert metrics['article_ids']['true_positive'] == 2
    for name in ('dimensions', 'units', 'relationships'):
        assert metrics[name]['false_positive'] == metrics[name]['false_negative'] == 1
        assert metrics[name]['f1'] == 0
    assert metrics['table_structure']['f1'] == 1
    assert metrics['table_cells']['f1'] == 0.5

def test_benchmark_reports_missing_regions_and_rejects_ambiguous_predictions():
    from facade_dspy.evaluation.benchmark import evaluate

    truth, prediction = inputs()
    prediction['unit']['bbox'] = [0, 0.5, 1, 1]
    report = evaluate(truth, [prediction])
    assert report['cases'][0]['status'] == 'missing_prediction'
    assert report['metrics']['article_ids']['false_negative'] == 2
    assert report['unlabelled_predictions'] == 1
    with pytest.raises(ValueError, match='Duplicate prediction'):
        evaluate(truth, [prediction, prediction])

def test_benchmark_distinguishes_matching_articles_in_different_details():
    from facade_dspy.evaluation.benchmark import evaluate

    truth, prediction = inputs()
    expected = truth['cases'][0]['expected']
    for value in (expected, prediction['extraction']):
        value['details'].append(dict(value['details'][0], id='alternate', title='Alternate detail'))
        value['nodes'].append(dict(value['nodes'][0], id='alternate-connector', detail_id='alternate'))
    prediction['extraction']['relations'][0]['source'] = 'alternate-connector'

    metrics = evaluate(truth, [prediction])['metrics']
    assert metrics['article_ids']['f1'] == 1
    assert metrics['relationships']['false_positive'] == metrics['relationships']['false_negative'] == 1

def test_benchmark_cli_reads_saved_json_without_extraction(tmp_path):
    truth, prediction = inputs()
    labels = tmp_path / 'truth.json'
    predictions = tmp_path / 'proposals.json'
    labels.write_text(json.dumps(truth), encoding='utf-8')
    predictions.write_text(json.dumps([prediction]), encoding='utf-8')
    result = subprocess.run(
        [
            sys.executable,
            '-B',
            '-m',
            'facade_dspy.evaluation.benchmark',
            '--ground-truth',
            str(labels),
            '--predictions',
            str(predictions),
        ],
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=45,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['metrics']['article_ids']['f1'] == 1

# test_fixing_comparison.py

def records(sheet, path):
    participants = [
        dict(role='fixed_part', article='Clamp'),
        dict(role='host', article='32463'),
    ]
    return page_records(
        [
            dict(
                page=13,
                system={'type': None},
                article_database=[],
                assembly_database=[
                    dict(
                        relation='fixed',
                        participants=participants,
                        fastener_assigned=dict(type='screw', passes_through=path, engages_in='32463'),
                    ),
                    dict(
                        relation='other',
                        participants=[dict(role='source', article=sheet), dict(role='target', article='glass')],
                    ),
                ],
            )
        ],
        13,
    )

def test_fixing_match_is_independent_of_ordered_path():
    reference = records('Silicone sealant', ['Clamp', 'Aluminium bent sheet'])
    equivalent = records('Silicone sealant on backing rod', ['Clamp', 'Aluminum bent sheet'])
    missing = records('Silicone sealant', [])
    reversed_path = records('Silicone sealant', ['Aluminium bent sheet', 'Clamp'])

    assert reference['relationships'] == equivalent['relationships']
    assert reference['fixings'] == equivalent['fixings'] == missing['fixings'] == reversed_path['fixings']
    assert reference['fixing_paths'] == equivalent['fixing_paths']
    assert not missing['fixing_paths']
    assert reference['fixing_paths'] != reversed_path['fixing_paths']

def test_occurrence_suffix_needs_matching_source_label():
    from facade_dspy.evaluation.compare_batch import occurrence_name

    row = dict(label='Double glazing unit (glassR)', sources=[dict(page=10, kind='detail', text='Double glazing unit')])
    assert occurrence_name(row, 10) == 'double glazing unit'
    assert occurrence_name(row, 11) == 'double glazing unit (glassr)'

def test_a_part_with_no_occurrence_is_named_by_itself_not_by_the_last_article():
    articles = [
        dict(profile_id='A100', label='A100', occurrence_id=None, sources=[]),
        dict(profile_id=None, label='gasket', occurrence_id=None, sources=[]),
    ]
    found = page_records(
        [
            dict(
                page=13,
                system={'type': None},
                article_database=articles,
                assembly_database=[
                    dict(
                        relation='fixed',
                        participants=[dict(role='fixed_part', article='A100'), dict(role='host', article='glass')],
                    )
                ],
            )
        ],
        13,
    )
    [(relation, participants, _)] = found['assemblies']
    assert ('fixed_part', 'gasket') not in participants
