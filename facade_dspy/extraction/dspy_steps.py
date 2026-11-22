"""DSPy steps of the classification process that fill gaps left in validated detail outputs.

Each step is a typed dspy.Signature whose output uses the deliverable vocabulary, wrapped in
dspy.BestOfN with a deterministic reward (no model grades itself):

- ClassifyDrawing      step 6: view type of a detail whose drawing type is unknown;
- ClassifyFWR          step 8: bar / piece / parameter for an article the knowledge file cannot type;
- ExtractPieceSpacing  step 9: edge_spacing / spacing of a PIECE, only from printed values;
- ClassifyRelation     Assembly DB: relation of a relation left as 'other', with fastener only for 'fixed'.

A step's answer is accepted only when its reward is 1 (every value printed in the quoted evidence,
vocabulary respected, required clarification present). Accepted answers are marked
evidence_status 'visual' with the step name in inference_reason; rejected ones change nothing.

Each accepted step is saved as it completes; rerunning with the same --out reuses the saved steps and
only runs the rest (rejected and failed steps are tried again). A saved step is reused only while its
step contract is unchanged (prompt, schema, backend, model, its STEP_VERSIONS entry). --max-calls counts paid
calls only, so reused steps never use it up. --budget-usd is the cumulative cap for that folder. A budget or credential error
stops the run at once instead of being retried.

    python -m facade_dspy.extraction.dspy_steps <run-or-snapshot> --out <folder> --budget-usd 1
"""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Literal

import dspy
from pydantic import BaseModel, Field

from facade_dspy.backends.budget import BudgetStopped
from facade_dspy.catalogue import deliverables
from facade_dspy.output.published import publish
from facade_dspy.knowledge import rules
from facade_dspy.catalogue.edge_spacing import edge_to_centre
from facade_dspy.knowledge.numbers import NUMBER as PRINTED_NUMBER, printed_number
from facade_dspy.contracts.schema import validate_output
from facade_dspy.core.locking import exclusive_lock
from facade_dspy.core.storage import dump, read, intermediate
from facade_dspy.core.tool_protocol import FRESH_READ, AuthenticationFailure, InsufficientCredits

RELATIONS = ('clamped', 'bonded', 'fixed', 'supported', 'movement', 'insertion', 'other')
VIEWS = ('profile_2d', 'assembly_section_2d', 'assembly_isometric', 'assembly_orthographic', 'table')
NUMBER = re.compile(r'(?<![\d.,])' + PRINTED_NUMBER)
# Errors that end the run: BestOfN must not retry or swallow them.
FATAL = (BudgetStopped, AuthenticationFailure, InsufficientCredits)
# One version per step: bump a step by hand when the code that accepts its answer (its reward, run_step)
# changes, so only that step's saved answers are read again (a shared version re-read every step).
# How an accepted answer is applied runs again on every run and needs no bump.
# ExtractPieceSpacing 2: one edge_spacing calculation in mm, offset_unit, negative E/C rejected (#179).
STEP_VERSIONS = {'ClassifyDrawing': 1, 'ClassifyFWR': 1, 'ExtractPieceSpacing': 2, 'ClassifyRelation': 1}


# --- typed outputs -------------------------------------------------------------------------------


class DrawingDecision(BaseModel):
    view_type: Literal['profile_2d', 'assembly_section_2d', 'assembly_isometric', 'assembly_orthographic', 'table']
    reason: str
    evidence: str = ""


class FWRDecision(BaseModel):
    article_type: Literal['bar', 'piece', 'parameter']
    reason: str
    evidence: str = ""


class EdgeReading(BaseModel):
    printed_value: float
    unit: str
    rail_end: Literal['x0', 'x1'] | None = None
    measured_from: Literal['rail_end', 'dimension_line']
    offset: float | None = Field(default=None, description='Printed dimension-line offset; positive inward.')
    offset_unit: str | None = Field(default=None, description='Unit printed with the offset; null when it has none.')


class SpacingReading(BaseModel):
    value: float
    unit: str
    bound: Literal['exact', 'minimum', 'maximum', 'interval', 'approx'] | None = None


class PieceSpacing(BaseModel):
    edge_spacing: EdgeReading | None = None
    spacing: SpacingReading | None = None
    evidence: str = Field(description='Printed text or dimension labels quoted exactly; empty if nothing is printed.')


class RelationDecision(BaseModel):
    relation: Literal['clamped', 'bonded', 'fixed', 'supported', 'movement', 'insertion', 'other']
    relation_clarification: str | None = None
    fastener_type: str | None = Field(default=None, description="Only for 'fixed': the fastener shown, e.g. screw.")
    evidence: str


# --- signatures -------------------------------------------------------------------------------------


class ClassifyDrawing(dspy.Signature):
    """Decide what the catalogue drawing in source.png shows: profile_2d (cross-section of ONE article),
    assembly_section_2d (section through several articles put together), assembly_isometric (3D view of
    an assembly), assembly_orthographic (elevation/plan of an assembly) or table. Judge only the image."""

    detail: dict = dspy.InputField()
    decision: DrawingDecision = dspy.OutputField()


class ClassifyFWR(dspy.Signature):
    """Classify how this curtain-wall article is measured and supplied (FWR type).
    bar: a profile cut to a length that changes with the facade size (a cutting formula such as "d - 115").
    piece: a fixed-size item whose count changes with the spacing (a printed count, spacing or edge distance,
    "fixed at points"); a part of fixed printed length placed at intervals is a piece.
    parameter: material measured by length, perimeter or volume, with no fabrication (gasket, tape, sealant).
    Deciding question: does its length change with the facade size (bar), or is its length fixed and its
    count changes (piece)? A table decides first, then printed text.
    Decide only from printed words (name, description, note, table) and quote them; a drawn shape alone
    decides nothing."""

    article: dict = dspy.InputField()
    decision: FWRDecision = dspy.OutputField()


class ExtractPieceSpacing(dspy.Signature):
    """Read how this PIECE is distributed along its rail, only from values printed on the page.
    edge_spacing: from a rail end (x0 or x1) to the centre of the nearest piece; if the printed limit is
    measured to a dimension line, give that line and its printed offset with the offset's own unit. spacing: centre-to-centre between
    neighbouring pieces on the same rail, with max./min. as bound. Quote the printed text in evidence.
    Never measure from the image and never use general product knowledge; leave unknown fields null."""

    piece: dict = dspy.InputField()
    reading: PieceSpacing = dspy.OutputField()


class ClassifyRelation(dspy.Signature):
    """Classify how SOURCE is assembled with TARGET in the drawing: clamped (held by compression),
    bonded (adhesive or structural silicone), fixed (mechanical fastener; name the fastener type),
    supported (rests on / carries), movement (allowed to move), insertion (sits in a groove or clips in),
    or other with a clarification. Use only what the drawing shows; quote or describe the evidence."""

    claim: dict = dspy.InputField()
    decision: RelationDecision = dspy.OutputField()


OUTPUTS = {
    ClassifyDrawing: ('decision', DrawingDecision),
    ClassifyFWR: ('decision', FWRDecision),
    ExtractPieceSpacing: ('reading', PieceSpacing),
    ClassifyRelation: ('decision', RelationDecision),
}


# --- rewards (deterministic) ----------------------------------------------------------------------


def _located(inputs, quote):
    return rules.located_quote(quote, inputs.get('source_text'), inputs.get('bbox'))


def drawing_reward(args, pred):
    return float(pred.decision.view_type in VIEWS and _located(args['detail'], pred.decision.evidence))


def fwr_reward(args, pred):
    return float(_located(args['article'], pred.decision.evidence))


def _printed(value, text):
    # Signs are directions (inward/outward), not printed characters: compare magnitudes.
    return any(abs(abs(float(printed_number(n))) - abs(float(value))) < 1e-6 for n in NUMBER.findall(text or ''))


def spacing_reward(args, pred):
    """1 only when every number is printed in the quoted evidence and that quote is on the page."""
    reading, page_text = pred.reading, args['piece'].get('page_text') or ''
    if reading.edge_spacing is None and reading.spacing is None:
        return 0.0
    quote = reading.evidence.strip()
    if not _located(args['piece'], quote) or (page_text and rules.norm(quote) not in rules.norm(page_text)):
        return 0.0
    edge = reading.edge_spacing
    values = [
        v
        for v in (edge and edge.printed_value, edge and edge.offset, reading.spacing and reading.spacing.value)
        if v is not None
    ]
    if not all(_printed(v, quote) for v in values):
        return 0.0
    readings = [item for item in (edge, reading.spacing) if item is not None]
    if any(not rules.printed_unit(item.unit, quote) for item in readings):
        return 0.0
    if edge and edge.offset_unit and not rules.printed_unit(edge.offset_unit, quote):
        return 0.0
    # A negative edge reading is resolved by edge_to_centre (absolute result, flagged), as in article_db.
    if reading.spacing and reading.spacing.value < 0:
        return 0.0
    bound = reading.spacing.bound if reading.spacing else None
    if bound == 'maximum' and 'max' not in rules.norm(quote) or bound == 'minimum' and 'min' not in rules.norm(quote):
        return 0.0
    if edge and edge.measured_from == 'dimension_line' and edge.offset is None:
        return 0.0
    if edge and edge_to_centre(edge.printed_value, edge.unit, _edge_reference(edge)) is None:
        return 0.0  # no or unknown unit: cannot be converted to mm (#179)
    return 1.0


def _edge_reference(edge):
    return dict(
        rail_end=edge.rail_end,
        measured_from=edge.measured_from,
        offset=edge.offset,
        offset_unit=(edge.offset_unit or edge.unit) if edge.offset is not None else None,
    )


def relation_reward(args, pred):
    decision = pred.decision
    if decision.relation == 'other' and not (decision.relation_clarification or '').strip():
        return 0.0
    if decision.fastener_type and decision.relation != 'fixed':
        return 0.0
    return float(_located(args['claim'], decision.evidence))


# --- adapter: route every call through the budgeted backend -----------------------------------------


class BackendAdapter(dspy.JSONAdapter):
    """Sends the signature's instructions, typed inputs and output schema to the project's budgeted
    vision backend (one call per attempt), so DSPy modules run on the same receipts and budget.
    Each attempt, failed ones included, gets its own numbered folder. A budget or credential error is
    kept in `fatal` and refuses every later attempt, so run_step can stop the run with it."""

    def __init__(self, backend=None, folder=None):
        super().__init__()
        self.backend, self.folder, self.receipts, self.fatal = backend, folder, [], None

    def __call__(self, lm, lm_kwargs, signature, demos, inputs):
        name, model = next(
            (field, out)
            for sig, (field, out) in OUTPUTS.items()
            if set(sig.output_fields) == set(signature.output_fields) == {field}
            and sig.instructions == signature.instructions
        )
        if self.fatal is not None:
            raise self.fatal
        self.folder.mkdir(parents=True, exist_ok=True)
        earlier = len(list(self.folder.glob('attempt-*')))
        attempt = self.folder / f'attempt-{earlier:02}'
        attempt.mkdir(exist_ok=False)
        for image in self.folder.glob('*.png'):
            shutil.copy2(image, attempt / image.name)
        dump(attempt / 'inputs.json', {k: v for k, v in inputs.items()})
        # A step asked again (the next BestOfN attempt, or a rerun of a step not accepted: an accepted
        # step is saved and never asked again) sends the same request; replaying the saved reply would
        # give the same rejected answer, so it is a fresh, paid request.
        fresh = FRESH_READ.set(FRESH_READ.get() or earlier > 0)
        try:
            reply = self.backend.execute(
                'review', signature.instructions, model.model_json_schema(), attempt, lambda: None
            )
        except Exception as error:
            if isinstance(error, FATAL):
                self.fatal = error
            self.receipts.append(dict(folder=str(attempt), error=type(error).__name__ + ': ' + str(error)[:200]))
            raise
        finally:
            FRESH_READ.reset(fresh)
        self.receipts.append(dict(folder=str(attempt), raw_response=reply.get('raw_response')))
        return [{name: model.model_validate(reply['output'])}]


def run_step(signature, reward, backend, folder, n=2, **inputs):
    """BestOfN over the backend; returns (output or None, receipts). None unless the reward is 1.
    A budget or credential error raised by any attempt is raised again here and stops the run."""
    adapter = BackendAdapter(backend, folder)
    field = OUTPUTS[signature][0]
    with dspy.context(lm=dspy.LM('openai/catalogue-backend', cache=False), adapter=adapter):
        module = dspy.BestOfN(module=dspy.Predict(signature), N=n, reward_fn=reward, threshold=1.0)
        try:
            prediction = module(**inputs)
        except Exception as error:  # every attempt failed to parse or the backend refused
            if adapter.fatal is not None:
                raise adapter.fatal
            return None, adapter.receipts + [dict(error=type(error).__name__ + ': ' + str(error)[:200])]
    if adapter.fatal is not None:
        raise adapter.fatal
    if prediction is None:  # BestOfN caught every attempt's error
        return None, adapter.receipts
    accepted = reward(inputs, prediction) == 1.0
    return (getattr(prediction, field) if accepted else None), adapter.receipts


# --- applying the steps to detail outputs -------------------------------------------------------------


def _evidence(page, text, located):
    return [
        dict(page=page, kind='detail', bbox=span['bbox'], text=text)
        for span in located['source_text']
        if rules.located_quote(text, [span], located['bbox'])
    ]


def proposal_boxes(record):
    from facade_dspy.output.relationship_status import canonical_id

    docid = 'pdf:' + record['metadata']['source_sha256']
    return {
        canonical_id('detail', docid, record['unit']['unit_id'], detail['id']): detail['bbox']
        for detail in record['extraction']['details']
    }


def _mark(target, step, reason):
    target['evidence_status'] = 'visual'
    target['inference_reason'] = f'{step}: {reason}'.strip()


def step_contract(signature, backend):
    """What decides a step's answer besides its inputs: the prompt and schema sent, the backend and model,
    and its STEP_VERSIONS entry. A saved step is reused only while this is unchanged."""
    field, model = OUTPUTS[signature]
    text = json.dumps(
        dict(
            instructions=signature.instructions,
            inputs=sorted(signature.input_fields),
            output=field,
            schema=model.model_json_schema(),
        ),
        sort_keys=True,
    )
    return dict(
        step=signature.__name__,
        prompt_sha256=hashlib.sha256(text.encode()).hexdigest(),
        backend=type(backend).__name__,
        model=getattr(backend, 'model', None),
        version=STEP_VERSIONS[signature.__name__],
    )


def _saved_step(signature, folder, inputs, contract):
    """(output, receipts) of a step accepted earlier with the same inputs and contract, else None."""
    path = folder / 'step.json'
    if not path.exists():
        return None
    record = read(path)
    if (
        record.get('inputs') != json.loads(json.dumps(inputs, default=str))
        or record.get('contract') != contract
        or record.get('output') is None
    ):
        return None
    return OUTPUTS[signature][1].model_validate(record['output']), record['receipts']


def _step(signature, reward, backend, folder, **inputs):
    """run_step, saved as soon as it finishes. Only an accepted step is stored in step.json and reused on
    a rerun with the same inputs and contract, so it is not paid twice; a rejected or failed step is not
    stored and is tried again on the next run. Returns (output or None, receipts)."""
    value, receipts = run_step(signature, reward, backend, folder, **inputs)
    if value is not None:
        dump(
            folder / 'step.json',
            dict(
                step=signature.__name__,
                contract=step_contract(signature, backend),
                inputs=inputs,
                output=value.model_dump(mode='json'),
                receipts=receipts,
            ),
        )
    return value, receipts


def complete(outputs, backend, workdir, images, page_text=None, max_calls=50, page_spans=None, detail_boxes=None):
    """Fill gaps in validated detail outputs. images: {page: Path to page PNG}. Returns (outputs, log).
    Each accepted step is saved in its folder under workdir, so a rerun on the same workdir resumes.
    max_calls limits paid steps only: a step reused from an earlier run does not count."""
    page_text = page_text or {}
    page_spans = page_spans or {}
    detail_boxes = detail_boxes or {}
    log, calls = [], 0

    def run(signature, reward, name, page, **inputs):
        """(output or None, receipts, log extras), or None when the step needs a paid call and
        max_calls paid calls were already made."""
        nonlocal calls
        folder = workdir / name
        saved = _saved_step(signature, folder, inputs, step_contract(signature, backend))
        if saved is not None:
            return saved + (dict(resumed=True),)
        if calls >= max_calls:
            return None
        calls += 1
        folder.mkdir(parents=True, exist_ok=True)
        if page in images and not (folder / 'source.png').exists():
            shutil.copy2(images[page], folder / 'source.png')
        return _step(signature, reward, backend, folder, **inputs) + ({},)

    for output in outputs:
        page, did = output['page'], output['detail_id']
        # Readable local id plus a short hash of the full id, so two details never share a step folder.
        tag = (
            re.sub(r'[^A-Za-z0-9]+', '_', did.split(':')[-1])[:24] + '_' + hashlib.sha256(did.encode()).hexdigest()[:8]
        )
        located = dict(source_text=page_spans.get(page, []), bbox=detail_boxes.get(did))
        step = output.get('view_type') is None and run(
            ClassifyDrawing,
            drawing_reward,
            f'{tag}_drawing',
            page,
            detail=dict(title=output.get('title'), page=page, **located),
        )
        if step:
            decision, receipts, resumed = step
            log.append(
                dict(step='ClassifyDrawing', detail_id=did, accepted=decision is not None, receipts=receipts, **resumed)
            )
            if decision:
                output['view_type'] = decision.view_type
        for i, article in enumerate(output['article_database']):
            name = article['profile_id'] or article['label']
            step = article['article_type'] is None and run(
                ClassifyFWR,
                fwr_reward,
                f'{tag}_fwr_{i}',
                page,
                article=dict(
                    profile_id=article['profile_id'],
                    label=article['label'],
                    role=article['profile_role'],
                    other=article['other'],
                    **located,
                ),
            )
            if step:
                decision, receipts, resumed = step
                log.append(
                    dict(
                        step='ClassifyFWR',
                        detail_id=did,
                        article=name,
                        accepted=decision is not None,
                        receipts=receipts,
                        **resumed,
                    )
                )
                if decision:
                    article['article_type'] = decision.article_type
                    article.setdefault('other', {})['fwr_reason'] = dict(
                        value=decision.reason, evidence=_evidence(page, decision.evidence, located)
                    )
            step = (
                article['article_type'] == 'piece'
                and not article.get('edge_spacing')
                and not article.get('spacing')
                and run(
                    ExtractPieceSpacing,
                    spacing_reward,
                    f'{tag}_spacing_{i}',
                    page,
                    piece=dict(
                        profile_id=article['profile_id'],
                        label=article['label'],
                        role=article['profile_role'],
                        page_text=page_text.get(page, ''),
                        **located,
                    ),
                )
            )
            if step:
                reading, receipts, resumed = step
                log.append(
                    dict(
                        step='ExtractPieceSpacing',
                        detail_id=did,
                        article=name,
                        accepted=reading is not None,
                        receipts=receipts,
                        **resumed,
                    )
                )
                if reading:
                    edge = reading.edge_spacing
                    if edge:
                        # The one edge_spacing calculation (#179); spacing_reward accepted only resolvable readings.
                        reference = _edge_reference(edge)
                        result = edge_to_centre(edge.printed_value, edge.unit, reference)
                        article['edge_spacing'] = dict(
                            value=result['value'],
                            unit='mm',
                            printed_value=edge.printed_value,
                            offset_applied=result['offset_applied'],
                            edge_reference=reference,
                            evidence=_evidence(page, reading.evidence, located),
                        )
                    if reading.spacing:
                        article['spacing'] = dict(
                            value=reading.spacing.value,
                            unit=reading.spacing.unit,
                            bound=reading.spacing.bound,
                            evidence=_evidence(page, reading.evidence, located),
                        )
                    article['missing_information'] = [
                        m for m in article['missing_information'] if m not in ('edge_spacing', 'spacing')
                    ]
                    if edge and result['abs_corrected']:
                        article['missing_information'].append(
                            'edge_spacing: negative end-to-centre result made positive; check the reading'
                        )
                    _mark(article, 'ExtractPieceSpacing', 'values printed on the page')
        for j, item in enumerate(output['assembly_database']):
            step = item['relation'] == 'other' and run(
                ClassifyRelation,
                relation_reward,
                f'{tag}_relation_{j}',
                page,
                claim=dict(
                    participants=item['participants'],
                    clarification=item.get('relation_clarification'),
                    evidence=[e.get('text') for e in item['evidence']],
                    **located,
                ),
            )
            if not step:
                continue
            decision, receipts, resumed = step
            log.append(
                dict(
                    step='ClassifyRelation',
                    detail_id=did,
                    assembly_id=item['assembly_id'],
                    accepted=decision is not None,
                    receipts=receipts,
                    **resumed,
                )
            )
            if decision and decision.relation != 'other':
                item['relation'], item['relation_clarification'] = decision.relation, None
                if decision.relation == 'fixed' and decision.fastener_type and not item.get('fastener_assigned'):
                    item['fastener_assigned'] = dict(article_id=None, type=decision.fastener_type)
                    item['missing_information'].append('fastener article and path not identified')
                item['evidence'] = item['evidence'] + _evidence(page, decision.evidence, located)
                _mark(item, 'ClassifyRelation', decision.evidence)
    return [validate_output(o) for o in outputs], log


def main():
    from dotenv import load_dotenv

    from facade_dspy.backends.budget import Budget
    from facade_dspy.backends.backend_factory import side_tool_backend
    from facade_dspy.backends.model import add_side_backend_arguments
    from facade_dspy.output.publication import published_directory

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--budget-usd', type=float, required=True)
    parser.add_argument('--max-calls', type=int, default=50)
    add_side_backend_arguments(parser)
    args = parser.parse_args()
    load_dotenv()
    source = published_directory(args.run)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)  # an existing --out resumes: finished steps are reused
    budget = Budget(out, args.budget_usd, 0.1)
    with exclusive_lock(out / '.steps.lock'):
        # A run in this --out that was killed: what its calls still held is unverified (released below).
        budget.recover_in_flight()
        try:
            outputs = read(intermediate(source, 'detail_outputs'))
            images = {int(p.stem[1:]): p for p in (source / 'images').glob('p*.png')}
            # The page's own transcription (Stage 1 source_text), used to check that quoted evidence is printed.
            text, spans, boxes = {}, {}, {}
            for path in (source / 'proposals').glob('*.json'):
                record = read(path)
                page = record.get('unit', {}).get('pdf_page')
                spans.setdefault(page, []).extend(record.get('source_text', []))
                boxes.update(proposal_boxes(record))
                text.setdefault(page, []).extend(item.get('text', '') for item in record.get('source_text', []))
            page_text = {page: '\n'.join(lines) for page, lines in text.items()}
            backend = side_tool_backend(args, args.run, out, budget)
            completed, log = complete(
                outputs, backend, out / 'steps', images, page_text, args.max_calls, page_spans=spans, detail_boxes=boxes
            )
            catalogue = completed[0]['catalogue'] if completed else source.name
            article_db, assembly_db = deliverables.build(catalogue, completed)
            dump(out / 'data/internal/detail_outputs.json', completed)
            published, assemblies, _ = publish(article_db, assembly_db, dict(articles=[]))
            dump(out / 'data/article_db.json', published)
            dump(out / 'data/assembly_db.json', assemblies)
            dump(
                out / 'data/questions.json',
                [
                    dict(page=output['page'], detail_id=output['detail_id'], message=message)
                    for output in completed
                    for message in output.get('unresolved', [])
                ],
            )
            dump(out / 'dspy_steps_log.json', log)
            print(dict(calls=len(log), accepted=sum(item['accepted'] for item in log), out=str(out)))
        finally:
            budget.release_unverified()  # sent without a reply: released, kept as unverified


class ProductionAdapter(dspy.JSONAdapter):
    """Typed DSPy boundary; budget, raw receipts and retries stay with the backend/queue."""

    def __init__(self, backend, task, model, folder, heartbeat):
        super().__init__()
        self.backend, self.task, self.model = backend, task, model
        self.folder, self.heartbeat, self.reply = folder, heartbeat, None

    def __call__(self, lm, lm_kwargs, signature, demos, inputs):
        self.reply = self.backend.execute(
            self.task, inputs['prompt'], self.model.model_json_schema(), self.folder, self.heartbeat
        )
        return [dict(result=self.model.model_validate(drop_empty_extra_keys(self.model, self.reply['output'])))]


def drop_empty_extra_keys(model, output):
    """A reply key the schema does not know, holding no value (null/empty), carries no reading:
    drop it instead of rejecting the whole page. Unknown keys WITH a value still fail validation."""
    from pydantic import ValidationError

    try:
        model.model_validate(output)
        return output
    except ValidationError as error:
        problems = error.errors()
    if not problems or any(
        p['type'] != 'extra_forbidden' or p.get('input') not in (None, '', [], {}) for p in problems
    ):
        return output
    import copy

    output = copy.deepcopy(output)
    for problem in problems:
        *path, key = problem['loc']
        holder = output
        for step in path:
            holder = holder[step]
        holder.pop(key, None)
    return output


def execute_typed(backend, task, prompt, model, folder, heartbeat):
    """One DSPy prediction through the existing accountable backend, without a second network client."""
    signature = dspy.Signature(
        {'prompt': (str, dspy.InputField()), 'result': (model, dspy.OutputField())},
        instructions='Read the source using the supplied instructions.',
    )
    adapter = ProductionAdapter(backend, task, model, folder, heartbeat)
    with dspy.context(lm=dspy.LM('openai/catalogue-backend', cache=False), adapter=adapter):
        dspy.Predict(signature)(prompt=prompt)
    return adapter.reply


if __name__ == '__main__':
    main()
