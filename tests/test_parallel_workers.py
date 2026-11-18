"""--workers N: same outputs as one worker, each job once, budget reservations exact. No paid models."""

import threading
from pathlib import Path
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from facade_dspy.backends.budget import Budget, BudgetStopped
from facade_dspy.core.storage import read
from helpers.pipeline import FakeBackend, pdf_file, no_external_network  # noqa: F401  (fixture)

FILES = [
    'data/article_db.json',
    'data/assembly_db.json',
    'data/article_table.json',
    'data/review.json',
    'data/questions.json',
    'data/internal/measurements.json',
    'data/internal/relationships.json',
    'data/internal/components.json',
]


def _run(tmp_path, name, workers, calls):
    pdf = (
        pdf_file(tmp_path / 'fixture.pdf', pages=8)
        if not (tmp_path / 'fixture.pdf').exists()
        else tmp_path / 'fixture.pdf'
    )
    agent = FacadeExtractionAgent(
        out=tmp_path / name, budget_usd=10, workers=workers, backend_factory=lambda r, b: FakeBackend(calls)
    )
    return agent, agent(pdf_url=pdf.as_uri())


def test_parallel_workers_match_one_worker_and_resume_makes_no_calls(tmp_path):
    one, four = [], []
    _, single = _run(tmp_path, 'one', 1, one)
    agent, parallel = _run(tmp_path, 'four', 4, four)
    assert (
        parallel.coverage['complete_proposal_pages'] == single.coverage['complete_proposal_pages'] == list(range(1, 9))
    )
    assert sorted(four) == sorted(one)  # every job ran exactly once, nothing duplicated
    for name in FILES:
        assert read(Path(parallel.output_directory) / name) == read(Path(single.output_directory) / name), name
    before = len(four)
    agent(pdf_url=(tmp_path / 'fixture.pdf').as_uri())
    assert len(four) == before


def test_budget_reservations_are_exact_across_threads(tmp_path):
    budget = Budget(tmp_path, 2.0, 0.5)
    granted, stopped = [], []

    def reserve(n):
        try:
            granted.append(budget.reserve(f'r{n}', {}))
        except BudgetStopped:
            stopped.append(n)

    threads = [threading.Thread(target=reserve, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(granted) == 4 and len(stopped) == 4
    assert budget.summary()['committed_estimate_usd'] == 2.0


def test_shared_search_ocr_cache_reused_by_a_new_run_folder(tmp_path, monkeypatch):
    from facade_dspy.document import source
    from facade_dspy.core.storage import dump

    calls = []

    def fake_ocr(pdf_path, number):
        calls.append(number)
        return {'text': f'page {number} text', 'method': 'ocr', 'printed_page': None}

    monkeypatch.setattr(source, '_ocr_page', fake_ocr)
    monkeypatch.setenv('FACADE_OCR_WORKERS', '1')
    monkeypatch.setenv('FACADE_OCR_CACHE', str(tmp_path / 'shared'))
    pages = [dict(pdf_page=n, native_text='') for n in (1, 2, 3)]

    def run_folder(name):
        run = tmp_path / name
        run.mkdir()
        dump(run / 'source.json', {'source_sha256': 'abc'})
        source._search_ocr(run, pages)
        return run

    first = run_folder('first')
    assert calls == [1, 2, 3]
    second = run_folder('second')
    assert calls == [1, 2, 3]  # the new folder took every page from the shared cache
    for n in (1, 2, 3):
        name = f'search_ocr_v1/p{n:04}.json'
        assert (first / name).read_bytes() == (second / name).read_bytes()
    monkeypatch.setattr(source, '_ocr_settings', lambda: 'other-engine-settings')
    run_folder('third')
    assert calls == [1, 2, 3, 1, 2, 3]  # changed OCR settings never reuse old results
