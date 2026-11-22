"""Synthetic PDFs, page readings and the fake model backend used by pipeline tests."""

import socket
import pytest
import pymupdf
from facade_dspy.core.storage import read
from facade_dspy.core.tool_protocol import IncompleteRead


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    connect = socket.socket.connect

    def guarded(sock, address):
        if isinstance(address, tuple) and address[0] not in ['127.0.0.1', '::1', 'localhost']:
            raise AssertionError('External network/model calls are forbidden in tests')
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, 'connect', guarded)


def pdf_file(path, pages=2):
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page()
        page.insert_text(
            (50, 70),
            f'Demo manufacturer / Demo system / 2026\nPage {n + 1}\nA100 connector 52 mm; V100 screw, material unknown',
        )
    doc.save(path)
    doc.close()
    return path


def page_result(number, unit=None):
    y = 0.12 if not unit else (unit['bbox'][1] + unit['bbox'][3]) / 2
    box = [0.1, max(0, y - 0.03), 0.5, min(1, y + 0.03)]
    return dict(
        pdf_page=number,
        page_kind='detail',
        details=[dict(id='d', title='Synthetic fixture detail', drawing_refs=[], bbox=box)],
        nodes=[
            dict(
                id='a',
                detail_id='d',
                article_id='A100',
                kind='component_instance',
                label='Fixture connector',
                material=None,
                quantity=None,
                callout=None,
                bbox=box,
            ),
            dict(
                id='s',
                detail_id='d',
                article_id='V100',
                kind='fastener',
                label='Fixture screw',
                material=None,
                quantity=1,
                callout='2',
                bbox=box,
            ),
        ],
        relations=[
            dict(
                source='a',
                predicate='fastened_by',
                target='s',
                basis='drawing_reading',
                condition='Fixture only',
                bbox=box,
                evidence='Leader from screw callout 2 to connector A100',
            )
        ],
        measurements=[dict(subject='a', property='width', value=52, unit=None, datum=None, condition=None, bbox=box)],
        tables=[
            dict(
                id='t',
                title='Synthetic table',
                columns=['Article', 'Value'],
                units=[None, None],
                rows=[dict(cells=['A100', '52'], bbox=box)],
                footnotes=['Unit is unknown in this fixture'],
                bbox=box,
            )
        ],
        instructions=[],
        unresolved=['Material and engineering applicability remain unknown'],
    )


class FakeBackend:
    def __init__(self, calls, mode=None):
        self.calls = calls
        self.mode = mode

    def execute(self, task, prompt, schema, folder, heartbeat=lambda: None):
        self.calls.append(task)
        if task == 'identity':
            output = dict(
                manufacturer_brand='Demo',
                legal_manufacturer=None,
                system_id='demo:facade',
                document_name='Synthetic fixture catalogue',
                edition='2026',
                copyright_notice=None,
                evidence_pages=[1, 2],
                unresolved=[],
            )
        elif task == 'extraction':
            unit = read(folder / 'scope.json')
            if self.mode == 'truncate_once' and self.calls.count('extraction') == 1:
                raise IncompleteRead('Synthetic truncation')
            output = dict(unit_id=unit['unit_id'], source_text=[], extraction=page_result(unit['pdf_page'], unit))
        elif task == 'relation_check':
            unit = read(folder / 'scope.json')
            verdict = 'unsupported' if self.mode == 'relation_unsupported' else 'supported'
            output = dict(
                unit_id=unit['unit_id'],
                verdicts=[
                    dict(
                        claim_id=c['claim_id'],
                        source=c['source'],
                        predicate=c['predicate'],
                        target=c['target'],
                        verdict=verdict,
                        reason='Test simulation',
                        bbox=c['bbox'],
                    )
                    for c in read(folder / 'relations.json')
                ],
            )
        else:
            unit = read(folder / 'scope.json')
            output = dict(
                unit_id=unit['unit_id'],
                findings=[dict(severity='error', message='Synthetic unsupported unit', bbox=unit['bbox'])]
                if self.mode == 'review_error' or (self.mode == 'review_error_p1' and unit['pdf_page'] == 1)
                else [],
                scope='Test simulation, not a real model review',
            )
        return dict(output=output, reported_cost_usd=0, cache_hit=False, model='test fake; no actual model call')
