"""The checks of a read region against its page images: the pilot source review and the relation check."""

import json

from pydantic import ValidationError

from cwc_catalogue.backends.budget import BudgetStopped
from cwc_catalogue.contracts.prompts import RELATION_RULES, REVIEW_RULES
from cwc_catalogue.contracts.schema import RelationCheck, VisualReview
from cwc_catalogue.core.storage import dump, objecthash, read, result_path
from cwc_catalogue.core.tool_protocol import RUN_STOPS, ReplyRejected, ToolFailure
from cwc_catalogue.document.source import prepare_images
from cwc_catalogue.backends.typed_reply import execute_typed
from cwc_catalogue.knowledge import rules
from cwc_catalogue.output.relationship_status import box_inside, box_overlap, no_locator
from cwc_catalogue.output.relationship_status import relationship_status, unresolved_errors

# What a model call is expected to fail with: a backend failure (ToolFailure and its kinds, a network error
# of the call included: NetworkGuard), a reply that does not fit the schema (ValidationError) or a
# reply a check refuses on purpose (ReplyRejected). The region is then left for review. Anything else - a
# KeyError, TypeError, a plain ValueError (a bad unpack) or OSError (a missing file, an encoding error) from
# our own code - is a bug: it stops the run with its traceback instead of passing for a skipped page.
EXPECTED_FAILURES = (ToolFailure, ValidationError, ReplyRejected)

class SourceChecks:
    """Mixed into CatalogueAgent: uses its queue, backend, run folder and contracts."""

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
        reply = execute_typed(self.backend, 'review', prompt, VisualReview, folder)
        review = VisualReview.model_validate(reply['output'])
        if review.unit_id != unit_id:
            raise ReplyRejected('Review belongs to another region')
        for f in review.findings:
            a, b, c, d = f.bbox
            if not 0 <= a <= c <= 1 or not 0 <= b <= d <= 1:
                raise ReplyRejected('Invalid source-review locator')
        return dict(**review.model_dump(), tool_receipt=reply, review_status='model_checked_not_human_verified')

    def candidate_relations(self, record):
        """Relationships that pass every static rule and have at least one part with a printed article ID; only
        these are worth a verification call (a relation with no numbered part passes on the static rules alone)."""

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

    def _verify_relations(self, unit_id: str) -> dict:
        """Ask the reader to confirm each statically valid relationship against the page images."""

        unit = next(u for u in self.units if u['unit_id'] == unit_id)
        record = read(result_path(self.run, unit))
        folder = self.run / 'relation_inputs' / objecthash(unit_id)[:20]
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
        dump(folder / 'relations.json', claims)
        prompt = (
            RELATION_RULES
            + self._support_inputs(unit, folder)
            + 'FOCUS PAGE BOX (full-page coordinates): '
            + json.dumps(focus)
            + '\nUNIT: '
            + json.dumps(unit)
        )
        try:
            reply = execute_typed(self.backend, 'relation_check', prompt, RelationCheck, folder)
        finally:
            # The images are copies made for this call (a rerun makes them again, the same): only the claims
            # sent (relations.json) are kept, to trace a verdict.
            for image in folder.glob('*.png'):
                try:
                    image.unlink()
                except OSError:  # held by another program (Windows): left, never the reason a check fails
                    pass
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
                no_locator(v.bbox)
                or not box_inside(v.bbox, unit['bbox'], rules.SCOPE_TOLERANCE)
                or not v.reason.strip()
                or (v.claim_id in enriched and not box_overlap(v.bbox, enriched[v.claim_id]))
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
        self.queue.register(
            job,
            'relationship_verification',
            uid,
            [result_path(self.run, unit), self.contracts['relationship_verification']],
            [jid],
            {'review_status': 'model_check_not_human_approval'},
        )
        state = self._resumable_job_state(job)
        if state != 'pending':
            return None  # completed, or failed/stale: relations stay unverified, no blind paid retry

        def verify(spec):
            check = self.profiling.call('relationship_verification', self._verify_relations, unit_id=uid)
            dump(target, check)
            return self._job_result([target], [check['tool_receipt']])

        try:
            self._run_twice(job, verify)
        except BudgetStopped:
            return 'budget_stopped'
        except RUN_STOPS:
            raise
        except EXPECTED_FAILURES:
            return None  # unverified relationships are never graph-eligible
        return None

    def _critical_review_errors(self, unit, jid, review):
        """Review errors still open after relationship verification. An error whose named relationships the
        verifier already rejected is settled (that relationship is excluded) and does not stop the document."""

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
