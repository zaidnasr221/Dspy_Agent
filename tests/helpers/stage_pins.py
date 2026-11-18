"""Pins of the code that decides what each stage stores, so a forgotten STAGE_VERSIONS bump is caught.

A checkpoint is reused while its stage contract (prompt, schema, backend/model, knowledge, version) is
unchanged. Code that changes what a stage stores without changing its prompt or schema must bump the
stage's version by hand (core/reading_contract.STAGE_VERSIONS; dspy_steps.STEP_VERSIONS, one per
saved step). tests/test_stage_versions.py compares this code with tests/stage_code_pins.json and fails when it
changed while the version did not.

The hash is taken over the syntax tree without docstrings, so comments, docstrings and formatting never
count. After a change:
- it can change what the stage stores: bump the version, then run
      python tests/helpers/stage_pins.py
- it cannot (a refactor, a log message): run
      python tests/helpers/stage_pins.py --output-unchanged <stage>
  and say why in the commit, so the reviewer sees the decision.
"""

import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / 'facade_dspy'
PINS = ROOT / 'tests' / 'stage_code_pins.json'

AGENT = 'pipeline/agent.py:FacadeExtractionAgent.'
DSPY = 'extraction/dspy_steps.py:'
# What turns a reply into the stored result of each stage, besides its prompt and schema.
STAGE_CODE = {
    'document_identity': [AGENT + '_read_identity'],
    'region_extraction': [
        AGENT + '_read_visual',
        AGENT + '_support_inputs',
        'contracts/schema.py',
        'contracts/normalize.py',
        'knowledge/rules.py',
        'document/source.py:prepare_images',
        DSPY + 'ProductionAdapter',
        DSPY + 'drop_empty_extra_keys',
        DSPY + 'execute_typed',
        # With --trace-fixing-paths the traces fill fastener paths of the stored region result.
        'extraction/fixing_trace.py:trace_empty_paths',
        'extraction/fixing_trace.py:overlaps',
    ],
    'selected_source_verification': [AGENT + '_review_visual', AGENT + '_critical_review_errors'],
    'relationship_verification': [AGENT + '_verify_relations', AGENT + 'candidate_relations', 'knowledge/rules.py'],
}
# Each dspy step has its own version (dspy_steps.STEP_VERSIONS): the code that decides which answer is
# accepted and stored in step.json (run_step, BackendAdapter, _located), plus the step's reward.
# How an accepted answer is applied (complete, _evidence, _mark) is not stored: it runs again on every run,
# and a changed step input is caught by the saved inputs, so it needs no version.
DSPY_SHARED = [DSPY + name for name in ('run_step', 'BackendAdapter', '_located')]
DSPY_STEPS = {
    'ClassifyDrawing': [DSPY + 'drawing_reward'],
    'ClassifyFWR': [DSPY + 'fwr_reward'],
    # spacing_reward accepts a reading only when the one edge_spacing calculation resolves it (#179).
    'ExtractPieceSpacing': [
        DSPY + 'spacing_reward',
        DSPY + '_printed',
        DSPY + '_edge_reference',
        'catalogue/edge_spacing.py:edge_to_centre',
        'catalogue/edge_spacing.py:_embedded_unit',
    ],
    'ClassifyRelation': [DSPY + 'relation_reward'],
}
STAGE_CODE.update({f'dspy_steps.{step}': DSPY_SHARED + own for step, own in DSPY_STEPS.items()})


def versions():
    sys.path.insert(0, str(ROOT))
    from facade_dspy.core.reading_contract import STAGE_VERSIONS
    from facade_dspy.extraction.dspy_steps import STEP_VERSIONS

    return dict(STAGE_VERSIONS, **{f'dspy_steps.{step}': version for step, version in STEP_VERSIONS.items()})


def _without_docstrings(node):
    for item in ast.walk(node):
        body = getattr(item, 'body', None)
        if (
            isinstance(item, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            item.body = body[1:] or [ast.Pass()]
    return node


def code_hash(target):
    """sha256 of a module ('contracts/schema.py') or of one function or class in it
    ('pipeline/agent.py:FacadeExtractionAgent._read_visual'), docstrings, comments and layout excluded."""
    path, _, name = target.partition(':')
    node = ast.parse((PACKAGE / path).read_text(encoding='utf-8'))
    for part in filter(None, name.split('.')):
        node = next(
            item
            for item in node.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and item.name == part
        )
    return hashlib.sha256(ast.dump(_without_docstrings(node), include_attributes=False).encode()).hexdigest()


def current():
    known = versions()
    return {
        stage: dict(version=known[stage], code={target: code_hash(target) for target in targets})
        for stage, targets in STAGE_CODE.items()
    }


def problems(pinned, now):
    """Messages for stages whose code changed while their version did not, or whose pins are stale."""
    found = []
    for stage, state in now.items():
        old = pinned.get(stage)
        if old == state:
            continue
        changed = sorted(t for t in state['code'] if (old or {}).get('code', {}).get(t) != state['code'][t])
        if old is None or old['version'] == state['version']:
            found.append(
                f"{stage}: {', '.join(changed) or 'pins'} changed but its version is still {state['version']}. "
                'If this can change what the stage stores, bump the version, then run '
                '`python tests/helpers/stage_pins.py`; if it cannot, run '
                f'`python tests/helpers/stage_pins.py --output-unchanged {stage}` and say why in the commit.'
            )
        else:
            found.append(
                f"{stage}: version is now {state['version']}; refresh the pins with `python tests/helpers/stage_pins.py`."
            )
    return found


def update(output_unchanged=()):
    pinned = json.loads(PINS.read_text(encoding='utf-8')) if PINS.exists() else {}
    now, refused = current(), []
    for stage, state in now.items():
        old = pinned.get(stage)
        if (
            old
            and old['version'] == state['version']
            and old['code'] != state['code']
            and stage not in output_unchanged
        ):
            refused.append(stage)
            continue
        pinned[stage] = state
    pinned = {stage: state for stage, state in pinned.items() if stage in now}
    PINS.write_text(json.dumps(pinned, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    return refused


if __name__ == '__main__':
    args = sys.argv[1:]
    unchanged = args[args.index('--output-unchanged') + 1 :] if '--output-unchanged' in args else []
    refused = update(unchanged)
    for stage in refused:
        print(f'{stage}: its code changed and its version did not; bump it, or pass --output-unchanged {stage}')
    sys.exit(1 if refused else 0)
