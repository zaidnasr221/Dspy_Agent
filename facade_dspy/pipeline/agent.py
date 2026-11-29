"""Bounded DSPy agent: deterministic checks control the selected visual backend."""

from pathlib import Path
from facade_dspy.core.code_refs import PROJECT_ROOT
import json
import re
import shutil
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import dspy
from dotenv import load_dotenv
from facade_dspy.core.storage import dump, read, objecthash, safe_path
from facade_dspy.core.queue import WorkQueue, digest
from facade_dspy.core.reading_contract import contract, write_contract
from facade_dspy.document.source import (
    acquire,
    index,
    make_units,
    split_unit,
    drawing_unit,
    drawing_cut,
    prepare_images,
    catalogue_support,
)
from facade_dspy.contracts.schema import Identity, VisualResult, VisualReview, RelationCheck, prune, validate
from facade_dspy.contracts.normalize import UNASSIGNED_DETAIL, normalize
from facade_dspy.contracts.prompts import IDENTITY_RULES, READING_RULES, RELATION_RULES, REVIEW_RULES
from facade_dspy.contracts.prompts import PIECE_LAYOUT_RULES
from facade_dspy.knowledge import rules
from facade_dspy.knowledge.numbers import names_spacing
from facade_dspy.backends.budget import Budget, BudgetStopped
from facade_dspy.core.tool_protocol import (
    AuthenticationFailure,
    FRESH_READ,
    IncompleteRead,
    InsufficientCredits,
    MalformedReply,
    NetworkGuard,
    RateLimitFailure,
    ReplyRejected,
    ToolFailure,
)
from pydantic import ValidationError
from dspy.utils.exceptions import DSPyError
from facade_dspy.backends.model import resolve_model
from facade_dspy.backends.model import make_backend_factory
from facade_dspy.core.storage import result_path
from facade_dspy.core.locking import exclusive_lock
from facade_dspy.output.publication import publish, published_directory
from facade_dspy.extraction.dspy_steps import execute_typed


from time import perf_counter


class StageTimer:
    def start(self):
        self.started = perf_counter()

    def call(self, stage, function, *args, **kwargs):
        """function(*args, **kwargs), with its duration logged; its result or exception is unchanged."""
        started = perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            print(f'[timing] {stage}: {perf_counter() - started:.2f}s', flush=True)

    def finish(self, outcome, error_type=None):
        total = perf_counter() - getattr(self, 'started', perf_counter())
        print(f'[timing] total: {total:.2f}s ({outcome}{", " + error_type if error_type else ""})', flush=True)


# What a model call is expected to fail with: a backend failure (ToolFailure and its kinds, a network error
# of the call included: NetworkGuard), a reply that does not fit the schema (ValidationError, DSPyError) or a
# reply a check refuses on purpose (ReplyRejected). The region is then left for review. Anything else - a
# KeyError, TypeError, a plain ValueError (a bad unpack) or OSError (a missing file, an encoding error) from
# our own code - is a bug: it stops the run with its traceback instead of passing for a skipped page.
EXPECTED_FAILURES = (ToolFailure, ValidationError, ReplyRejected, DSPyError)


class CatalogueSignature(dspy.Signature):
    """Turn a PDF URL into evidence-backed proposed knowledge and review artifacts."""

    pdf_url: str = dspy.InputField()
    output_directory: str = dspy.OutputField()
    coverage: dict = dspy.OutputField()


def existing_bundle(folder, source_sha):
    """(published snapshot, its document.json) of a saved run of the same PDF bytes."""
    folder = published_directory(Path(folder))
    doc = read(folder / 'document.json')
    if doc.get('sha256', doc.get('source_sha256')) != source_sha:
        raise ValueError('Saved results belong to a different source PDF')
    return folder, doc


def relation_feedback_items(candidates, verdicts):
    """Limit the follow-up to uncertain or unanswered claims."""
    by_id = {verdict['claim_id']: verdict for verdict in verdicts}
    return {
        claim_id: by_id[claim_id]['reason'] if claim_id in by_id else 'No verdict returned'
        for claim_id, _ in candidates
        if claim_id not in by_id or by_id[claim_id]['verdict'] == 'uncertain'
    }


class FacadeExtractionAgent(dspy.Module):
    """Fixed-stage tool agent: evidence jobs, not an unbounded model-controlled loop."""

    signature = CatalogueSignature

    def __init__(
        self,
        out='runs',
        budget_usd=None,
        reserve_usd=0.5,
        model=None,
        reuse=None,
        replay=False,
        pilot_pages=None,
        index_only=False,
        backend_factory=None,
        backend=None,
        target_pages=None,
        relation_feedback=False,
        workers=1,
        retry_failed=False,
        retry_pages=None,
        fresh_read=False,
    ):
        super().__init__()
        self.workers = max(1, int(workers or 1))
        load_dotenv(PROJECT_ROOT / '.env', override=False)
        self.model_config = resolve_model(backend, model)
        self.out = Path(out)
        self.cap = budget_usd
        self.reserve = reserve_usd
        self.model = self.model_config.model
        self.reuse = reuse
        self.replay = replay
        self.pilot_pages = pilot_pages
        self.index_only = index_only
        self.backend_factory = backend_factory or make_backend_factory(self.model_config)
        self.target_pages = tuple(dict.fromkeys(target_pages or ()))
        if self.target_pages and (replay or reuse):
            raise ValueError(
                "Target pages require a fresh extraction; replay the published snapshot without target pages"
            )
        self.relation_feedback = relation_feedback
        # Failed jobs are never retried blindly; these ask for it explicitly (same --out folder).
        self.retry_failed = bool(retry_failed)
        self.retry_pages = tuple(dict.fromkeys(retry_pages or ()))
        if (self.retry_failed or self.retry_pages) and (replay or index_only):
            raise ValueError('Retrying failed pages needs a model run; not with --replay or --index-only')
        # A retried region replays its saved reply for free (useful after a validator fix); --fresh-read
        # pays for a new read of the retried regions instead, e.g. when the saved reply itself is bad.
        self.fresh_read = bool(fresh_read)
        self.retried = set()
        if self.fresh_read and not (self.retry_failed or self.retry_pages):
            raise ValueError('--fresh-read applies to retried regions; use it with --retry-failed or --retry-pages')
        self.support_plan = {}
        self.backend = None
        self.queue = None
        self.run = None
        self.profiling = StageTimer()
        self.inspect_document = dspy.Tool(
            self._read_identity,
            name='inspect_document',
            desc='Read the PDF cover and notice images to propose manufacturer, system and edition identity.',
        )
        self.read_region = dspy.Tool(
            self._read_visual,
            name='read_region',
            desc='Read the registered PDF region with the selected visual backend and return schema-validated proposals.',
        )
        self.review_source = dspy.Tool(
            self._review_visual,
            name='verify_region',
            desc='Compare a proposed region against its source image; report questions/errors, never engineering approval.',
        )
        self.verify_relations = dspy.Tool(
            self._verify_relations,
            name='verify_relationships',
            desc='Confirm or reject each statically valid relationship in a region against its source images.',
        )

    def _heartbeat(self):
        """Backends call this while they wait for a reply; one process runs a run (.agent.lock) and the
        job store has no leases, so there is nothing to renew."""

    def _support_inputs(self, unit, folder):
        candidates = self.support_plan.get(str(unit['pdf_page']), [])
        if not self.target_pages:
            return ''
        search = self.run / 'search_ocr_v1' / f'p{unit["pdf_page"]:04}.json'
        ocr = read(search)['text'] if search.exists() else ''
        if ocr:
            (folder / 'ocr_search_hints.txt').write_text(ocr, encoding='utf-8')
        if not candidates:
            return '\nOCR search hints help locate labels. Confirm them on the image.\n' if ocr else ''
        for candidate in candidates:
            page = candidate['pdf_page']
            shutil.copy2(self.run / 'images' / f'p{page:04}.png', folder / f'support_p{page:04}.png')
        dump(folder / 'support_pages.json', candidates)
        return (
            '\nSupporting images are separately numbered original PDF pages. Use them to disambiguate '
            'the target drawing only when the article variant or explicit reference matches. OCR text is a lookup aid. '
            'Do not transcribe support labels as target text or put support geometry at target coordinates. '
            'Keep uncertain assembly claims unresolved.\n'
        )

    def _layout_rules(self, unit, folder):
        """The piece-layout rules, for a page whose text (native or OCR) prints a spacing, edge-distance,
        bound or count word, and for a page with no text to check."""
        search = self.run / 'search_ocr_v1' / f'p{unit["pdf_page"]:04}.json'
        text = (folder / 'native.txt').read_text(encoding='utf-8') + (read(search)['text'] if search.exists() else '')
        return PIECE_LAYOUT_RULES if not text.strip() or names_spacing(text) else ''

    def _read_visual(self, unit_id: str) -> dict:
        """Read one registered region, with full source context and isolated read-only tools."""
        unit = next(u for u in self.units if u['unit_id'] == unit_id)
        folder = self.run / 'tool_inputs' / objecthash(unit_id)[:20]
        focus = self.profiling.call('image_preparation', prepare_images, self.run, unit, folder)
        prompt = (
            READING_RULES
            + self._layout_rules(unit, folder)
            + self._support_inputs(unit, folder)
            + '\nFOCUS PAGE BOX: '
            + json.dumps(focus)
            + '\nUNIT: '
            + json.dumps(unit)
            + '\nDOCUMENT: '
            + json.dumps(self.identity, ensure_ascii=False)
        )
        reply = execute_typed(self.backend, 'extraction', prompt, VisualResult, folder, self._heartbeat)
        visual = self.profiling.call('response_schema_validation', VisualResult.model_validate, reply['output'])
        if visual.unit_id != unit_id:
            raise ReplyRejected('Response belongs to a different region')
        value, repairs = self.profiling.call('normalization', normalize, visual.extraction.model_dump())

        # One bad box or reference drops that item, not the region; this runs before any repair below
        # reads the reply, so a part on an unknown detail is dropped instead of failing the region.
        def content(v):
            # normalize's review bucket and the placeholder parts it creates for unresolved references
            # are not page content: a reply left with only those has nothing to publish.
            return (
                [d for d in v.get('details') or [] if d['id'] != UNASSIGNED_DETAIL]
                + [n for n in v.get('nodes') or [] if n.get('kind') != 'unresolved_reference']
                + list(v.get('tables') or [])
            )

        had = content(value)
        value, dropped = prune(value)
        repairs['notes'] += dropped
        if had and not content(value):
            raise ReplyRejected(
                'Every detail, part and table of the reply was dropped ('
                + '; '.join(dropped[:3])
                + '); the region stays failed: read it again with --retry-pages '
                + str(unit['pdf_page'])
                + ' --fresh-read (without --fresh-read the same saved reply is replayed)'
            )
        # A drawing number can be retained as a drawing reference, never a component identity.
        for node in value['nodes']:
            if node['article_id'] and rules.drawing_reference(node['article_id']):
                code = node['article_id']
                node['article_id'] = None
                node['kind'] = 'drawing_reference'
                repairs['notes'].append(
                    'Drawing reference ' + code + ' removed from article field; original reply retained.'
                )
                next(d for d in value['details'] if d['id'] == node['detail_id'])['drawing_refs'].append(code)
        value = self.profiling.call('structural_validation', validate, value, unit['pdf_page'])
        for span in visual.source_text:
            a, b, c, d = span.bbox
            if not 0 <= a <= c <= 1 or not 0 <= b <= d <= 1:
                raise ReplyRejected('Invalid transcription locator')
        return dict(
            unit=unit,
            extraction=value,
            source_text=[s.model_dump() for s in visual.source_text],
            metadata=dict(
                source_sha256=self.source['source_sha256'],
                identity=self.identity,
                review_status='proposed',
                method={
                    'openai': 'OpenAI Responses visual reading',
                    'anthropic': 'Anthropic Messages visual reading',
                }[self.model_config.backend],
                backend=self.model_config.backend,
                model=self.model,
                representation_repairs=repairs,
                tool_receipt=reply,
                bbox_precision='approximate full-page evidence locator; not CAD geometry',
            ),
        )

    def _review_visual(self, unit_id: str) -> dict:
        unit = next(u for u in self.units if u['unit_id'] == unit_id)
        record = read(result_path(self.run, unit))
        folder = self.run / 'review_inputs' / objecthash(unit_id)[:20]
        focus = self.profiling.call('image_preparation', prepare_images, self.run, unit, folder)
        proposal = record['extraction']
        dump(
            folder / 'proposal.json',
            dict(
                proposal, relations=[dict(r, claim_id=rules.claim_id(i)) for i, r in enumerate(proposal['relations'])]
            ),
        )
        prompt = (
            REVIEW_RULES
            + self._support_inputs(unit, folder)
            + 'FOCUS PAGE BOX (full-page coordinates): '
            + json.dumps(focus)
            + '\nUNIT: '
            + json.dumps(unit)
        )
        reply = execute_typed(self.backend, 'review', prompt, VisualReview, folder, self._heartbeat)
        review = VisualReview.model_validate(reply['output'])
        if review.unit_id != unit_id:
            raise ReplyRejected('Review belongs to another region')
        for f in review.findings:
            a, b, c, d = f.bbox
            if not 0 <= a <= c <= 1 or not 0 <= b <= d <= 1:
                raise ReplyRejected('Invalid source-review locator')
        return dict(**review.model_dump(), tool_receipt=reply, review_status='model_checked_not_human_verified')

    def candidate_relations(self, record):
        """Relationships that pass every static rule and have at least one part with a printed article ID (a
        relation with no numbered part is never published); only these are worth a verification call."""
        from facade_dspy.output.relationship_status import relationship_status

        value = record['extraction']
        nodes = {n['id']: n for n in value['nodes']}
        numbered = {i for i, n in nodes.items() if rules.literal_article(n['article_id'], n['kind'])}
        return [
            (rules.claim_id(i), r)
            for i, r in enumerate(value['relations'])
            if ({p['node_id'] for p in r.get('participants') or []} or {r['source'], r['target']}) & numbered
            and relationship_status(
                r, nodes[r['source']], nodes[r['target']], False, scope=record['unit']['bbox'], nodes=nodes
            )[0]
            == 'proposed'
        ]

    def _verify_relations(self, unit_id: str, feedback: dict | None = None) -> dict:
        """Ask the reader to confirm each statically valid relationship against the page images."""
        from facade_dspy.output.relationship_status import _inside, _no_locator, _overlap

        unit = next(u for u in self.units if u['unit_id'] == unit_id)
        record = read(result_path(self.run, unit))
        input_directory = 'relation_feedback_inputs' if feedback is not None else 'relation_inputs'
        folder = self.run / input_directory / objecthash(unit_id)[:20]
        focus = self.profiling.call('image_preparation', prepare_images, self.run, unit, folder)
        nodes = {n['id']: n for n in record['extraction']['nodes']}
        part = lambda n: dict(
            id=n['id'],
            kind=n['kind'],
            label=n['label'],
            article_id=n['article_id'],
            callout=n['callout'],
            bbox=n['bbox'],
        )
        claims = [
            dict(
                claim_id=ident,
                source=r['source'],
                predicate=r['predicate'],
                target=r['target'],
                basis=r['basis'],
                condition=r['condition'],
                evidence=r.get('evidence'),
                bbox=r['bbox'],
                source_part=part(nodes[r['source']]),
                target_part=part(nodes[r['target']]),
                fastener=part(nodes[r['fastener_id']]) if r.get('fastener_id') in nodes else None,
                passes_through=[part(nodes[x]) for x in r.get('passes_through') or [] if x in nodes],
                engages_in=part(nodes[r['engages_in']]) if r.get('engages_in') in nodes else None,
                participants=[dict(part(nodes[p['node_id']]), role=p['role']) for p in r.get('participants') or []],
                fixing_evidence=r.get('fixing_evidence'),
                fastener_position=r.get('fastener_position'),
                fastener_size=r.get('fastener_size'),
                distance_offsets=r.get('distance_offsets') or [],
            )
            for ident, r in self.candidate_relations(record)
        ]
        if feedback is not None:
            claims = [claim for claim in claims if claim['claim_id'] in feedback]
            dump(folder / 'feedback.json', feedback)
        dump(folder / 'relations.json', claims)
        prompt = (
            RELATION_RULES
            + self._support_inputs(unit, folder)
            + 'FOCUS PAGE BOX (full-page coordinates): '
            + json.dumps(focus)
            + '\nUNIT: '
            + json.dumps(unit)
        )
        if feedback is not None:
            prompt += (
                '\nRecheck only the claims in relations.json. Use feedback.json to locate missing evidence. '
                'Confirm endpoints and the complete fixing path from the drawing. '
                'If evidence is still insufficient, keep the verdict uncertain.'
            )
        reply = execute_typed(self.backend, 'relation_check', prompt, RelationCheck, folder, self._heartbeat)
        check = RelationCheck.model_validate(reply['output'])
        if check.unit_id != unit_id:
            raise ReplyRejected('Relationship check belongs to another region')
        asked = {c['claim_id']: rules.relation_key(c) for c in claims}
        enriched = {c['claim_id']: c['bbox'] for c in claims if c['participants'] or c['distance_offsets']}
        for v in check.verdicts:
            a, b, c, d = v.bbox
            if not 0 <= a <= c <= 1 or not 0 <= b <= d <= 1:
                raise ReplyRejected('Invalid relationship-check locator')
        # Verdicts for relationships that were not asked about are ignored; unanswered ones stay unverified.
        verdicts = []
        for v in check.verdicts:
            if asked.get(v.claim_id) != (v.source, v.predicate, v.target):
                continue
            item = v.model_dump()
            if v.verdict == 'supported' and (
                _no_locator(v.bbox)
                or not _inside(v.bbox, unit['bbox'], rules.SCOPE_TOLERANCE)
                or not v.reason.strip()
                or (v.claim_id in enriched and not _overlap(v.bbox, enriched[v.claim_id]))
            ):
                item['verdict'] = 'uncertain'
            verdicts.append(item)
        return dict(
            unit_id=unit_id,
            verdicts=verdicts,
            tool_receipt=reply,
            review_status='model_relationship_check_not_human_verified',
        )

    def _relation_job(self, unit, jid):
        """Verify a completed region's statically valid relationships; returns a stop status or None."""
        record = self.queue.committed_json(jid, result_path(self.run, unit))
        if record is None or not self.candidate_relations(record):
            return None
        uid = unit['unit_id']
        target = self.run / 'verifications' / (objecthash(uid)[:24] + '.json')
        job = uid + ':relation_check'
        params = {
            'review_status': 'model_check_not_human_approval',
            **({'relation_feedback': True} if self.relation_feedback else {}),
        }
        inputs = [result_path(self.run, unit), self.contracts['relationship_verification']]
        self.queue.register(
            job,
            'relationship_verification',
            uid,
            inputs,
            [jid],
            self._kept_feedback_setting(job, params, inputs, [jid]),
        )
        state = self._resumable_job_state(job)
        if state != 'pending':
            return None  # completed, or failed/stale: relations stay unverified, no blind paid retry

        def verify(spec):
            check = self.profiling.call('relationship_verification', self.verify_relations, unit_id=uid)
            receipts = [check['tool_receipt']]
            if self.relation_feedback:
                feedback = relation_feedback_items(self.candidate_relations(record), check['verdicts'])
                if feedback:
                    try:
                        revised = self.profiling.call(
                            'relationship_feedback', self.verify_relations, unit_id=uid, feedback=feedback
                        )
                    except (AuthenticationFailure, InsufficientCredits, RateLimitFailure):
                        raise
                    except EXPECTED_FAILURES as error:
                        check['feedback_error'] = type(error).__name__
                        revised = None
                    if revised is not None:
                        receipts.append(revised['tool_receipt'])
                        check['initial_verdicts'] = check['verdicts']
                        revised_ids = {verdict['claim_id'] for verdict in revised['verdicts']}
                        check['verdicts'] = [v for v in check['verdicts'] if v['claim_id'] not in revised_ids]
                        check['verdicts'].extend(revised['verdicts'])
                        check['feedback_receipt'] = revised['tool_receipt']
            dump(target, check)
            return self._job_result([target], receipts)

        try:
            self.queue.run(job, verify)
        except BudgetStopped:
            return 'budget_stopped'
        except (AuthenticationFailure, InsufficientCredits, RateLimitFailure):
            raise
        except EXPECTED_FAILURES:
            return None  # unverified relationships are never graph-eligible
        return None

    def _critical_review_errors(self, unit, jid, review):
        """Review errors still open after relationship verification. An error whose named relationships the
        verifier already rejected is settled (that relationship is excluded) and does not stop the document."""
        from facade_dspy.output.relationship_status import unresolved_errors

        record = self.queue.committed_json(jid, result_path(self.run, unit))
        if record is None:
            return [f for f in review['findings'] if f['severity'] == 'error']
        check = self.run / 'verifications' / (objecthash(unit['unit_id'])[:24] + '.json')
        committed = self.queue.committed_json(unit['unit_id'] + ':relation_check', check)
        verdicts = committed['verdicts'] if committed is not None else []
        value = record['extraction']
        decisions = rules.relation_verdicts(value['relations'], verdicts)
        return unresolved_errors(
            review['findings'], value['relations'], {n['id']: n for n in value['nodes']}, decisions
        )

    def _identity(self, bundle):
        path = self.run / 'identity.json'
        if bundle:
            doc = bundle[1]
            identity = dict(
                manufacturer_brand=doc.get('manufacturer_brand'),
                legal_manufacturer=doc.get('legal_manufacturer'),
                system_id=doc.get('system_id'),
                document_name=doc.get('document_name', doc.get('document_id', doc.get('source_document_id'))),
                edition=doc.get('edition'),
                copyright_notice=doc.get('copyright_notice'),
                evidence_pages=doc.get('evidence_pages', []),
                unresolved=doc.get('unresolved', [])
                + ['Identity reused from a matching-hash saved manifest; no new visual identity verification.'],
            )
            if path.exists() and read(path) != identity:
                raise ValueError('Saved identity changed; use a fresh replay directory')
            if not path.exists():
                dump(path, identity)
            return identity
        if self.backend is None:
            committed = self.queue.committed_json('document:identity', path)
            if committed is not None:
                return committed
            identity = Identity(
                manufacturer_brand=None,
                legal_manufacturer=None,
                system_id=None,
                document_name=None,
                edition=None,
                copyright_notice=None,
                evidence_pages=[],
                unresolved=['Identity requires source inspection.'],
            ).model_dump()
            return identity
        jid = 'document:identity'
        images = [
            self.run / 'images' / f'p{n:04}.png'
            for n in sorted({1, min(2, self.source['page_count']), self.source['page_count']})
        ]
        self.queue.register(
            jid,
            'document_identity',
            'document',
            [self.run / 'source.json', self.run / 'model_selection.json', self.contracts['document_identity']] + images,
            [f'p{n:04}:index' for n in sorted({1, min(2, self.source['page_count']), self.source['page_count']})],
        )
        state = self._resumable_job_state(jid)
        if state == 'completed':
            return self.queue.committed_json(jid, path)
        if state != 'pending':
            raise ValueError('Identity job requires explicit recovery; inspect the saved failure')

        def inspect(spec):
            value = self.inspect_document()
            dump(path, value['identity'])
            receipt = self.run / 'identity_tool_receipt.json'
            dump(receipt, value['tool_receipt'])
            return self._job_result([path, receipt], [value['tool_receipt']])

        self.queue.run(jid, inspect)
        return read(path)

    def _retry_requested(self):
        """--retry-failed / --retry-pages: put the selected failed jobs back to pending."""
        failed = self.queue.failed_jobs()

        def page(subject):
            match = re.match(r'p(\d+)(?::|$)', subject or '')
            return int(match[1]) if match else None

        chosen = [jid for jid, subject in failed if self.retry_failed or page(subject) in self.retry_pages]
        for jid in chosen:
            self.queue.retry(jid)
        self.retried = set(chosen)
        print(
            f'[retry] {len(chosen)} failed job(s) set to pending' + (': ' + ', '.join(chosen) if chosen else ''),
            flush=True,
        )
        return chosen

    def _kept_feedback_setting(self, job, params, inputs, dependencies):
        """A verification already paid for keeps the --relation-feedback setting it ran with: toggling the
        flag on a later run must not discard its verdicts and buy them again. The new setting applies to
        regions verified from now on, including one whose inputs changed and is verified again anyway."""
        if self.queue.status(job) not in ('completed', 'needs_review'):
            return params
        spec = self.queue.spec(job)
        current = {self.queue.ref(path): digest(path) for path in inputs}
        if spec.get('inputs') != current or spec.get('dependencies') != sorted(dependencies):
            return params
        kept = spec.get('params') or {}
        if {k: v for k, v in kept.items() if k != 'relation_feedback'} == {
            k: v for k, v in params.items() if k != 'relation_feedback'
        }:
            return kept
        return params

    def _resumable_job_state(self, jid):
        """Retry a failed job whose last attempt was stopped from outside (Ctrl-C, killed process,
        budget, credits, rate limit, rejected key); other failures need an explicit decision."""
        state = self.queue.status(jid)
        if state == 'failed':
            last = self.queue.last_attempt(jid)
            if last and last['status'] == 'interrupted':
                self.queue.retry(jid)
                return 'pending'
            error = last.get('error') if last and last['status'] == 'failed' else None
            error = error if isinstance(error, dict) else {}
            if error.get('type') in (
                'BudgetStopped',
                'InsufficientCredits',
                'RateLimitFailure',
                'KeyboardInterrupt',
                'AuthenticationFailure',
            ):
                self.queue.retry(jid)
                return 'pending'
        return state

    def _write_contracts(self):
        """One reading contract per stage, written once per run; a changed contract refuses the run."""
        selection = self.model_config.as_dict()
        stages = {
            'document_identity': (IDENTITY_RULES, Identity),
            'region_extraction': (READING_RULES + PIECE_LAYOUT_RULES, VisualResult),
            'selected_source_verification': (REVIEW_RULES, VisualReview),
            'relationship_verification': (RELATION_RULES, RelationCheck),
        }
        self.contracts = {
            stage: write_contract(self.run, contract(stage, prompt, model.model_json_schema(), selection))
            for stage, (prompt, model) in stages.items()
        }

    def _read_identity(self) -> dict:
        """Inspect only the prepared cover/notice images; never trust the filename as identity."""
        folder = self.run / 'identity_inputs'
        folder.mkdir(exist_ok=True)
        selected = sorted({1, min(2, self.source['page_count']), self.source['page_count']})
        for i, n in enumerate(selected):
            shutil.copy2(self.run / 'images' / f'p{n:04}.png', folder / ('source.png' if i == 0 else f'page{n}.png'))
        prompt = IDENTITY_RULES + str(selected)
        reply = self.backend.execute('identity', prompt, Identity.model_json_schema(), folder, self._heartbeat)
        identity = Identity.model_validate(reply['output']).model_dump()
        if any(p not in selected for p in identity['evidence_pages']):
            raise ReplyRejected('Identity evidence references an unseen page')
        return dict(identity=identity, tool_receipt=reply)

    def _seed(self, unit):
        path = self.run / 'unit_specs' / (objecthash(unit['unit_id'])[:24] + '.json')
        if not path.exists():
            dump(path, unit)
        elif read(path) != unit:
            raise ValueError('A saved unit changed unexpectedly')
        jid = unit['unit_id'] + ':extract'
        support = self.support_plan.get(str(unit['pdf_page']), [])
        evidence = [self.run / 'images' / f'p{item["pdf_page"]:04}.png' for item in support]
        if self.target_pages:
            evidence.append(self.run / 'catalogue_scope.json')
            search = self.run / 'search_ocr_v1' / f'p{unit["pdf_page"]:04}.json'
            if search.exists():
                evidence.append(search)
        # What decides the reading is its stage contract (prompt, schema, backend/model in use, knowledge,
        # output version), not the bytes of the source files: see core/reading_contract.py.
        self.queue.register(
            jid,
            'region_extraction',
            unit['unit_id'],
            evidence
            + [
                path,
                self.run / 'index' / f'p{unit["pdf_page"]:04}.json',
                self.run / 'identity.json',
                self.contracts['region_extraction'],
            ]
            + ([self.run / 'model_selection.json'] if (self.run / 'model_selection.json').exists() else []),
            [f'p{unit["pdf_page"]:04}:index'] + [f'p{item["pdf_page"]:04}:index' for item in support],
            {'scope': unit},
        )
        return jid

    def forward(self, pdf_url: str):
        self.out.mkdir(parents=True, exist_ok=True)
        # Third-party notices must not become fatal native stderr records in Windows PowerShell 5.1.
        with (
            (self.out / 'pipeline.log').open('a', encoding='utf-8', buffering=1) as log,
            redirect_stdout(log),
            redirect_stderr(log),
        ):
            print(datetime.now(timezone.utc).isoformat(), '[pipeline] started', flush=True)
            outcome = 'failed'
            error_type = None
            self.profiling.start()
            try:
                run = self.profiling.call('source_acquisition', acquire, pdf_url, self.out)
                print('[source] acquired', run, flush=True)
                # ponytail: one controller per PDF; reuse the durable queue for finer workers if throughput demands it.
                with exclusive_lock(run / '.agent.lock'):
                    result = self._run_document(run)
                print('[pipeline] finished:', result.coverage['status'], flush=True)
                outcome = result.coverage['status']
                return result
            except BaseException as exc:
                error_type = type(exc).__name__
                traceback.print_exc(file=log)
                raise
            finally:
                self.profiling.finish(outcome, error_type)

    def _run_document(self, run):
        self.run = run
        self.source = read(self.run / 'source.json')
        self.queue = WorkQueue(self.run / 'work')
        # Called under the run's .agent.lock: a job still marked running belongs to a stopped process.
        self.queue.recover()
        try:
            source_sha = self.source['source_sha256']
            if self.profiling.call('checkpoint_audit', self.queue.audit, preserve=True):
                raise ValueError('Checkpoint inputs/outputs changed; preserve this run and inspect it before resuming')
            if self.retry_failed or self.retry_pages:
                self._retry_requested()
            print('[local_index] started', flush=True)
            pages = self.profiling.call('local_index', index, self.run, self.queue)
            print('[local_index] completed:', len(pages), 'pages', flush=True)
            bundle = existing_bundle(self.reuse, source_sha) if self.reuse else None
            if self.replay and not bundle:
                raise ValueError('Replay requires a matching saved-results folder')
            from facade_dspy.pipeline.importer import import_regions, snapshot_plan

            replay_units = snapshot_plan(bundle[0]) if bundle else None
            if not self.replay and not self.index_only:
                if self.cap is None:
                    raise ValueError('Supply an explicit cumulative --budget-usd; no historic balance is assumed')
                selection = self.run / 'model_selection.json'
                if selection.exists() and read(selection) != self.model_config.as_dict():
                    raise ValueError(
                        'Backend/model selection changed; choose a fresh output folder to preserve existing results'
                    )
                if not selection.exists():
                    dump(selection, self.model_config.as_dict())
                self.budget = Budget(self.run, self.cap, self.reserve)
                self.budget.recover_in_flight()  # under .agent.lock: in-flight calls are from a stopped run
                self.backend = NetworkGuard(self.backend_factory(self.run, self.budget))
            if not self.index_only:
                self._write_contracts()  # an index-only run reads nothing
            try:
                self.identity = self.profiling.call('document_identity', self._identity, bundle)
            except BudgetStopped:
                self.identity = Identity(
                    manufacturer_brand=None,
                    legal_manufacturer=None,
                    system_id=None,
                    document_name=None,
                    edition=None,
                    copyright_notice=None,
                    evidence_pages=[],
                    unresolved=['Identity reading is blocked by the authorized budget.'],
                ).model_dump()
                self.units = self.profiling.call('region_planning', make_units, self.run, pages)
                return self._finish('budget_stopped_during_identity')
            if replay_units is None:
                self.units = self.profiling.call('region_planning', make_units, self.run, pages)
            else:
                plan = self.run / 'units.json'
                if not plan.exists():
                    dump(plan, replay_units)
                self.units = read(plan)
                by_id = {u['unit_id']: u for u in self.units}
                if any(by_id.get(u['unit_id']) != u for u in replay_units):
                    raise ValueError('Saved replay scope changed; choose a fresh output directory')
            if self.target_pages:
                self._prepare_target_scope(pages)
            if not (self.run / 'identity.json').exists():
                dump(self.run / 'identity.json', self.identity)
            if self.index_only:
                return self._finish('indexed_only')
            for unit in self.units:
                self._seed(unit)
            if replay_units is not None:
                self.profiling.call(
                    'saved_result_import', import_regions, self.run, bundle[0], self.source, self.queue, self.units
                )
            if self.replay:
                return self._finish('replayed_saved_results_no_model_calls')
            order, pilot = self._extraction_order(pages)
            return self._extract_units(order, pilot)
        finally:
            self.profiling.call('queue_snapshot', self.queue.snapshot)

    def _prepare_target_scope(self, pages):
        if not set(self.target_pages) <= {p['pdf_page'] for p in pages}:
            raise ValueError('Target pages must exist in the original PDF')
        scope_path = self.run / 'catalogue_scope.json'
        if scope_path.exists():
            scope = read(scope_path)
            if scope['target_pages'] != list(self.target_pages):
                raise ValueError('Target scope changed; choose a fresh output directory')
            self.support_plan = scope['support']
        else:
            self.support_plan = self.profiling.call(
                'catalogue_support', catalogue_support, self.run, pages, self.target_pages
            )
            dump(scope_path, dict(target_pages=list(self.target_pages), support=self.support_plan))
        scoped = set(self.target_pages) | {s['pdf_page'] for items in self.support_plan.values() for s in items}
        self.units = [u for u in self.units if u['pdf_page'] in scoped]
        dump(self.run / 'units.json', self.units)

    def _extraction_order(self, pages):
        parents = {u['parent'] for u in self.units if u['parent']}
        candidates = [u for u in self.units if not u['imported'] and u['unit_id'] not in parents]
        if self.target_pages:
            candidates = [u for u in candidates if u['pdf_page'] in self.target_pages]
        if self.pilot_pages:
            if self.target_pages and not set(self.pilot_pages) <= set(self.target_pages):
                raise ValueError('Pilot pages must be among the requested targets')
            if not any(p['pdf_page'] in self.pilot_pages for p in pages):
                raise ValueError('Pilot page selection does not match the document')
            candidates = [u for u in candidates if u['pdf_page'] in self.pilot_pages]
        else:
            scores = {
                p['pdf_page']: len(p['reference_candidates'])
                + min(len(p['native_text']) / 1000, 4)
                + (5 if p['table_candidates'] else 0)
                - (100 if re.search(r'contents|drawing overview', p['native_text'][:600], re.I) else 0)
                for p in pages
            }
            candidates = sorted(candidates, key=lambda u: -scores[u['pdf_page']])[:2]
        pilot = {u['unit_id'] for u in candidates}
        order = candidates + [u for u in self.units if u['unit_id'] not in pilot]
        if self.target_pages:
            # Read each target's article evidence before its drawing, once per physical page.
            order = []
            scheduled = set()
            for page in dict.fromkeys([*(self.pilot_pages or ()), *self.target_pages]):
                for number in [*(s['pdf_page'] for s in self.support_plan.get(str(page), [])), page]:
                    for unit in self.units:
                        if unit['pdf_page'] == number and unit['unit_id'] not in scheduled:
                            order.append(unit)
                            scheduled.add(unit['unit_id'])
        return order, pilot

    def _job_result(self, outputs, receipts, **fields):
        """A model job's result: its saved files and raw replies, and the cost of the calls not served from cache."""
        raw = [safe_path(self.run, r['raw_response']) for r in receipts if r.get('raw_response')]
        cost = sum(r.get('reported_cost_usd') or 0 for r in receipts if not r.get('cache_hit'))
        return {'outputs': [*outputs, *raw], 'new_api_cost_usd': cost, **fields}

    def _extraction_handler(self, u):
        def extract(spec):
            # --fresh-read: a retried region is read again instead of replaying its saved (paid) reply.
            fresh = FRESH_READ.set(self.fresh_read and u['unit_id'] + ':extract' in self.retried)
            try:
                record = self.profiling.call('region_extraction', self.read_region, unit_id=u['unit_id'])
            finally:
                FRESH_READ.reset(fresh)
            target = result_path(self.run, u)
            dump(target, record)
            return self._job_result([target], [record['metadata']['tool_receipt']], review_status='proposed')

        return extract

    def _run_extraction(self, jid, unit):
        """One extraction job. A complete but malformed reply (invalid JSON, schema mismatch) is read
        again once for the same whole region; if that fails too the job stays failed for --retry-failed.
        It is never split: only a reply cut short by its size (IncompleteRead) leads to smaller regions."""
        try:
            self.queue.run(jid, self._extraction_handler(unit))
        except MalformedReply as exc:
            print(f'[malformed] {unit["unit_id"]}: {str(exc)[:160]}; reading the same region once more', flush=True)
            self.queue.retry(jid)
            self.queue.run(jid, self._extraction_handler(unit))

    def _split(self, unit):
        """Smaller regions after a reply cut short by its size. A drawing region is cut only through an
        empty band between details; with no such band it is not split and the job stays failed."""
        cut = None
        if drawing_unit(unit):
            cut = drawing_cut(self.run, unit)
            if cut is None:
                print(
                    f'[split] {unit["unit_id"]}: no empty band between details; not split, left for review', flush=True
                )
                return []
        return split_unit(unit, cut)

    def _parallel_unit_work(self, unit):
        jid = self._seed(unit)
        state = self._resumable_job_state(jid)
        if state in ['failed', 'stale']:
            return 'skip', None  # Explicit recovery or valid cached replay is required; no blind paid retry.
        if state != 'completed':
            try:
                self._run_extraction(jid, unit)
            except BudgetStopped:
                return 'stop', 'budget_stopped'
            except (AuthenticationFailure, InsufficientCredits, RateLimitFailure):
                raise
            except IncompleteRead:
                return 'split', self._split(unit)
            except EXPECTED_FAILURES:
                return 'skip', None
        # Every read unit's relations are checked, support pages too: their assemblies are published.
        if not unit['imported'] and self._resumable_job_state(jid) == 'completed':
            stopped = self._relation_job(unit, jid)
            if stopped:
                return 'stop', stopped
        return 'ok', None

    def _extract_parallel(self, units):
        """--workers N: independent units run concurrently. Each job is claimed once in the queue, every
        model call reserves from the shared file-locked budget, and a stop drains the calls in flight."""
        pending = list(units)
        running = {}
        stop = None
        failure = None
        print(f'[extract] {len(pending)} units with {self.workers} workers', flush=True)
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            while pending or running:
                while pending and len(running) < self.workers and stop is None and failure is None:
                    unit = pending.pop(0)
                    running[pool.submit(self._parallel_unit_work, unit)] = unit
                if not running:
                    break
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in done:
                    unit = running.pop(future)
                    try:
                        kind, value = future.result()
                    except (AuthenticationFailure, InsufficientCredits, RateLimitFailure) as exc:
                        failure = failure or exc
                        continue
                    if kind == 'stop':
                        stop = stop or value
                    elif kind == 'split' and value:
                        self.units.extend(value)
                        dump(self.run / 'units.json', self.units)
                        pending[0:0] = value
        if failure is not None:
            raise failure
        if stop:
            return self._finish(stop)
        return self._finish('processing_finished_with_coverage_report')

    def _extract_units(self, order, pilot):
        reviewed, flagged = set(), set()
        position = 0
        if self.workers > 1:
            # Pilot units keep their sequential source check; everything after them can run in parallel.
            order = [u for u in order if u['unit_id'] in pilot] + [u for u in order if u['unit_id'] not in pilot]
        while position < len(order):
            unit = order[position]
            position += 1
            if self.workers > 1 and unit['unit_id'] not in pilot and (self.target_pages or pilot.issubset(reviewed)):
                return self._extract_parallel(order[position - 1 :])
            jid = self._seed(unit)
            if not self.target_pages and unit['unit_id'] not in pilot and not pilot.issubset(reviewed):
                return self._finish('pilot_not_validated')
            state = self._resumable_job_state(jid)
            if state == 'completed':
                pass
            elif state in ['failed', 'stale']:
                if self.target_pages and unit['unit_id'] in pilot:
                    return self._finish('pilot_failed_requires_review')
                continue  # Explicit recovery or valid cached replay is required; no blind paid retry.
            else:
                try:
                    self._run_extraction(jid, unit)
                except BudgetStopped:
                    return self._finish('budget_stopped')
                except (AuthenticationFailure, InsufficientCredits, RateLimitFailure):
                    raise
                except IncompleteRead:
                    children = self._split(unit)
                    if children:
                        self.units.extend(children)
                        dump(self.run / 'units.json', self.units)
                        order[position:position] = children
                    if unit['unit_id'] in pilot:
                        return self._finish('pilot_incomplete_requires_source_review')
                    continue
                except EXPECTED_FAILURES:
                    if unit['unit_id'] in pilot:
                        return self._finish('pilot_failed_requires_review')
                    continue
            # Every read unit's relations are checked, support pages too: their assemblies are published.
            if not unit['imported'] and self._resumable_job_state(jid) == 'completed':
                stopped = self._relation_job(unit, jid)
                if stopped:
                    return self._finish(stopped)
            if unit['unit_id'] in pilot and unit['unit_id'] not in reviewed:
                target = self.run / 'reviews' / (objecthash(unit['unit_id'])[:24] + '.json')
                review_job = unit['unit_id'] + ':source_review'
                self.queue.register(
                    review_job,
                    'selected_source_verification',
                    unit['unit_id'],
                    [result_path(self.run, unit), self.contracts['selected_source_verification']],
                    [jid],
                    {'review_status': 'model_check_not_human_approval'},
                )
                try:
                    review_state = self._resumable_job_state(review_job)
                    if review_state == 'completed':
                        review = self.queue.committed_json(review_job, target)
                    elif review_state in ['failed', 'stale']:
                        return self._finish('pilot_review_requires_explicit_recovery')
                    else:

                        def check_source(spec):
                            review = self.profiling.call(
                                'source_verification', self.review_source, unit_id=unit['unit_id']
                            )
                            dump(target, review)
                            return self._job_result([target], [review['tool_receipt']])

                        self.queue.run(review_job, check_source)
                        review = read(target)
                except BudgetStopped:
                    return self._finish('budget_stopped_during_pilot_review')
                except (AuthenticationFailure, InsufficientCredits, RateLimitFailure):
                    raise
                except EXPECTED_FAILURES:
                    return self._finish('pilot_review_failed')
                # Open errors on one pilot page go to questions.json; only when every pilot page has them is
                # the reading itself in doubt, and the run stops before paying for the rest. A run of chosen
                # target pages is a test: its errors go to questions.json and it reads every page.
                if self._critical_review_errors(unit, jid, review):
                    flagged.add(unit['unit_id'])
                    if pilot <= flagged and not self.target_pages:
                        return self._finish('pilot_source_check_found_errors')
                reviewed.add(unit['unit_id'])
                dump(
                    self.run / 'pilot_validation.json',
                    dict(
                        passed=pilot.issubset(reviewed) and not flagged,
                        reviewed_units=sorted(reviewed),
                        units_with_errors=sorted(flagged),
                        scope='Selected model source checks plus structural validation; not human engineering acceptance',
                    ),
                )
        return self._finish('processing_finished_with_coverage_report')

    def _finish(self, status):
        print('[export] generating outputs:', status, flush=True)
        if hasattr(self, 'budget'):
            self.budget.release_unverified()  # sent without reply: released, kept as unverified
        costs = self.budget.summary() if hasattr(self, 'budget') else dict(reported_cost_usd=0, model_calls_this_run=0)
        if self.model_config.backend in ('openai', 'anthropic') and hasattr(self, 'budget'):
            costs.update(
                input_precount_available=True,
                limit='The input token count and the output cap reserve the maximum at the listed prices. Usage receipts settle each call.',
            )
        coverage, snapshot = self.profiling.call(
            'reconciliation_and_exports',
            publish,
            self.run,
            self.queue,
            self.units,
            self.identity,
            status,
            costs,
        )
        return dspy.Prediction(output_directory=str(self.run), snapshot_directory=str(snapshot), coverage=coverage)
