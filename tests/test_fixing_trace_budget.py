"""#204: the fixing-trace command releases what a timed-out call held, even when the run stops on it."""

import sys

import pytest

from facade_dspy.backends import openai_api
from facade_dspy.backends.budget import Budget
from facade_dspy.extraction import fixing_trace
from facade_dspy.pipeline.agent import FacadeExtractionAgent
from helpers.pipeline import FakeBackend, pdf_file


def test_a_timed_out_call_does_not_keep_its_reservation(tmp_path, monkeypatch):
    pdf = pdf_file(tmp_path / 'fixture.pdf', pages=2)
    result = FacadeExtractionAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda *_: FakeBackend([]))(
        pdf_url=pdf.as_uri()
    )

    class Sender:
        def __init__(self, budget):
            self.budget = budget

    def times_out(extraction, source, folder, backend, heartbeat):
        attempt = backend.budget.reserve('trace', dict(backend='fake'), amount=0.1)
        backend.budget.mark_sent_without_reply(attempt, 'fake timeout')  # what a real backend does
        raise TimeoutError('The read operation timed out')

    monkeypatch.setattr(openai_api, 'OpenAIResponses', lambda run, budget, model, **_: Sender(budget))
    monkeypatch.setattr(fixing_trace, 'trace_empty_paths', times_out)
    out = tmp_path / 'traces'
    argv = ['fixing_trace', result.snapshot_directory, '--pages', '1', '--out', str(out), '--budget-usd', '0.5']
    monkeypatch.setattr(sys, 'argv', argv)
    with pytest.raises(TimeoutError):
        fixing_trace.main()
    summary = Budget(out, 0.5, 0.05).summary()
    assert summary['outstanding_reservations_usd'] == 0
    assert summary['unverified_calls'] == 1 and summary['unverified_reserved_usd'] == pytest.approx(0.1)
