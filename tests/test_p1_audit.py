from pathlib import Path

import pymupdf

from cwc_catalogue.knowledge import rules
from cwc_catalogue.extraction.agent import CatalogueAgent
from cwc_catalogue.document.source import content_box
from cwc_catalogue.core.storage import read
from helpers.pipeline import FakeBackend, pdf_file

def test_grounding_requires_a_complete_article_token():
    assert rules.grounded('235918', ['Isolator 235 918 (20.5mm)'])
    assert rules.grounded('A100', ['Article A100.'])
    assert not rules.grounded('235918', ['Only 235 918-20.5 is shown'])
    assert not rules.grounded('A100', ['Other parts XA1000 and A1000'])

def test_content_bounds_follow_page_rotation():
    with pymupdf.open() as doc:
        page = doc.new_page(width=400, height=600)
        page.draw_rect(pymupdf.Rect(30, 50, 95, 110), color=(0, 0, 0))
        page.set_rotation(90)
        box = content_box(page)
        assert box[0] > 0.79 and box[2] > 0.90
        assert box[1] < 0.09 and box[3] < 0.28

def test_page_filling_raster_is_kept_when_there_are_small_overlays():
    with pymupdf.open() as doc:
        page = doc.new_page(width=400, height=600)
        pixels = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 60), False)
        pixels.clear_with(200)
        page.insert_image(page.rect, pixmap=pixels)
        page.insert_text((30, 50), 'Overlay')
        assert content_box(page) == [0, 0, 1, 1]

def test_a_verdict_counts_only_for_the_claim_it_names():
    relation = {'source': 'a', 'predicate': 'supports', 'target': 'b'}
    verdict = dict(relation, verdict='supported')
    assert rules.relation_verdicts([relation], [verdict]) == {}  # names no claim
    assert rules.relation_verdicts([relation], [dict(verdict, claim_id='r1')]) == {'r1': 'supported'}
    assert rules.relation_verdicts([relation], [dict(verdict, claim_id='r1', target='c')]) == {}  # other parts
    assert rules.relation_verdicts(
        [relation], [dict(verdict, claim_id='r1'), dict(verdict, claim_id='r1', verdict='unsupported')]
    ) == {'r1': 'unsupported'}

def test_distinct_claims_with_the_same_endpoints_keep_separate_verdicts_on_replay(tmp_path):
    class VariantBackend(FakeBackend):
        def execute(self, task, prompt, schema, folder):
            reply = super().execute(task, prompt, schema, folder)
            if task == 'extraction':
                rows = reply['output']['extraction']['relations']
                rows.append(dict(rows[0], condition='Alternate assembly', evidence='Different callout'))
            elif task == 'relation_check':
                claims = read(folder / 'relations.json')
                for i, (verdict, claim) in enumerate(zip(reply['output']['verdicts'], claims)):
                    verdict['verdict'] = 'unsupported' if i == 0 else 'supported'
                    if 'claim_id' in claim:
                        verdict['claim_id'] = claim['claim_id']
            return reply

    pdf = pdf_file(tmp_path / 'fixture.pdf')
    result = CatalogueAgent(out=tmp_path / 'live', budget_usd=1, backend_factory=lambda r, b: VariantBackend([]))(
        pdf_url=pdf.as_uri()
    )
    live = read(Path(result.snapshot_directory) / 'data/internal/relationships.json')
    assert {row['relationship_status'] for row in live if row['condition'] == 'Fixture only'} == {'invalid'}
    assert {row['relationship_status'] for row in live if row['condition'] == 'Alternate assembly'} == {'proposed'}
    replay = CatalogueAgent(out=tmp_path / 'replay', reuse=result.output_directory, replay=True)(pdf_url=pdf.as_uri())
    assert read(Path(replay.snapshot_directory) / 'data/internal/relationships.json') == live
