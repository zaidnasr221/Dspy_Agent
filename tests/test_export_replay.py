def test_export_only_knowledge_preserves_existing_run_without_model_calls(tmp_path):
    from cwc_catalogue.pipeline.agent import FacadeExtractionAgent
    from helpers.pipeline import FakeBackend, pdf_file

    source = pdf_file(tmp_path / 'source.pdf', pages=2)
    calls = []

    def run():
        return FacadeExtractionAgent(out=tmp_path / 'run', budget_usd=1, backend_factory=lambda *_: FakeBackend(calls))(
            pdf_url=source.as_uri()
        )

    first = run()
    before = list(calls)
    second = run()
    assert calls == before
    assert first.coverage['complete_proposal_pages'] == second.coverage['complete_proposal_pages']
