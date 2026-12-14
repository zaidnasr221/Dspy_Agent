"""The golden mx_toggle deliverables scored against the engineer's sample of pages 22-23 (#185).

A change may raise a score; it must never lower one below the numbers it has today. After an improvement, raise
the baseline in the same commit. The sample is outside the repository: FACADE_GROUND_TRUTH names it, otherwise it
is looked for beside the repository; without it the test is skipped.
"""

import json
import os
from pathlib import Path

import pytest

from cwc_catalogue.evaluation.sheet_score import score

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT.parent / 'sample catalogue data extraction' / 'ground_truth_mx_toggle_p22_23.json'
EXPECTED = ROOT / 'tests' / 'golden' / 'mx_toggle' / 'expected' / 'article_db.json'
# right answers today, per field
BASELINE = dict(articles=8, constraint=3, edge_spacing=1, spacing=2, quantity=2, color=1)

def test_golden_scores_never_drop():
    sample = Path(os.environ.get('FACADE_GROUND_TRUTH') or SAMPLE)
    if not sample.exists():
        pytest.skip(f'{sample} is missing; set FACADE_GROUND_TRUTH to the engineer sample')
    report = score(json.loads(sample.read_text('utf-8')), json.loads(EXPECTED.read_text('utf-8')))
    right = dict(articles=report['articles']['right'], **{f: v['right'] for f, v in report['fields'].items()})
    dropped = {f: (right[f], n) for f, n in BASELINE.items() if right[f] < n}
    assert not dropped, f'score dropped (now, baseline): {dropped}'
