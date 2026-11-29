"""Pins of the code that decides what each stage stores, so a forgotten STAGE_VERSIONS bump is caught.

A checkpoint is reused while its stage contract (prompt, schema, backend/model, knowledge, version) is
unchanged. Code that changes what a stage stores without changing its prompt or schema must bump the
stage's version by hand (core/reading_contract.STAGE_VERSIONS; dspy_steps.STEP_VERSIONS, one per
saved step). tests/test_stage_versions.py compares this code with tests/stage_code_pins.json and fails when it
changed while the version did not.

The hash is taken over the syntax tree without docstrings, so comments, docstrings and formatting never
count. It covers each pinned target and everything it uses from the package, followed recursively: the
functions, classes and module constants of its own file, what it imports from other package files, and the
methods of its class it calls on self. So a helper (content_box) or a constant (FOCUS_PIXELS) is pinned
without being listed. After a change:
- it can change what the stage stores: bump the version, then run
      python tests/helpers/stage_pins.py
- it cannot (a refactor, a log message): run
      python tests/helpers/stage_pins.py --output-unchanged <stage>
  and say why in the commit, so the reviewer sees the decision.
"""

import ast
import hashlib
from copy import deepcopy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / 'facade_dspy'
PINS = ROOT / 'tests' / 'stage_code_pins.json'

AGENT = 'pipeline/agent.py:FacadeExtractionAgent.'
CHECKS = 'pipeline/checks.py:SourceChecks.'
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
    ],
    # The checks live in pipeline/checks.py; the agent methods they call are listed as the agent's own were followed.
    'selected_source_verification': [CHECKS + m for m in ('_review_visual', '_critical_review_errors')]
    + [AGENT + m for m in ('_heartbeat', '_support_inputs')],
    'relationship_verification': [CHECKS + m for m in ('_verify_relations', 'candidate_relations')]
    + [AGENT + m for m in ('_heartbeat', '_support_inputs')]
    + ['knowledge/rules.py'],
    # What each backend sends to the model (images, limits, parameters, address): BACKEND_REQUEST_VERSIONS.
    'backend.openai': ['backends/openai_api.py:OpenAIResponses', 'backends/http.py:HttpBackend.request'],
    'backend.anthropic': ['backends/anthropic_api.py:AnthropicMessages', 'backends/http.py:HttpBackend.request'],
}
# Each dspy step has its own version (dspy_steps.STEP_VERSIONS): the code that decides which answer is
# accepted and stored in step.json (run_step, BackendAdapter, _located), plus the step's reward.
# How an accepted answer is applied (complete, _evidence, _mark) is not stored: it runs again on every run,
# and a changed step input is caught by the saved inputs, so it needs no version.
DSPY_SHARED = [DSPY + name for name in ('run_step', 'BackendAdapter', '_located')]
DSPY_STEPS = {
    'ClassifyDrawing': [DSPY + 'drawing_reward'],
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
    from facade_dspy.core.reading_contract import BACKEND_REQUEST_VERSIONS, STAGE_VERSIONS
    from facade_dspy.extraction.dspy_steps import STEP_VERSIONS

    return dict(
        STAGE_VERSIONS,
        **{f'dspy_steps.{step}': version for step, version in STEP_VERSIONS.items()},
        **{f'backend.{name}': version for name, version in BACKEND_REQUEST_VERSIONS.items()},
    )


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


_MODULES = {}


def _module(path):
    """(definitions, constants, imported names, imported modules) of a package file, parsed once."""
    if path not in _MODULES:
        tree = ast.parse((PACKAGE / path).read_text(encoding='utf-8'))
        defs, constants, names, modules = {}, {}, {}, {}
        for item in tree.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defs[item.name] = item
            elif isinstance(item, (ast.Assign, ast.AnnAssign)):
                for target in item.targets if isinstance(item, ast.Assign) else [item.target]:
                    for name in ast.walk(target):
                        if isinstance(name, ast.Name):
                            constants[name.id] = item
            elif isinstance(item, ast.ImportFrom) and (item.module or '').startswith('facade_dspy'):
                base = item.module.removeprefix('facade_dspy').strip('.').replace('.', '/')
                for alias in item.names:
                    as_module = f'{base}/{alias.name}.py'.lstrip('/')
                    if (PACKAGE / as_module).is_file():
                        modules[alias.asname or alias.name] = as_module
                    elif (PACKAGE / f'{base}.py').is_file():
                        names[alias.asname or alias.name] = (f'{base}.py', alias.name)
        _MODULES[path] = (tree, defs, constants, names, modules)
    return _MODULES[path]


def _node(path, name):
    """The syntax node of a module ('') or of a dotted function, class or constant name in it."""
    tree, defs, constants, _, _ = _module(path)
    if not name:
        return tree
    first, *rest = name.split('.')
    node = defs.get(first) or constants.get(first)
    for part in rest:
        node = next(
            i
            for i in node.body
            if isinstance(i, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and i.name == part
        )
    return node


def _uses(path, name, node):
    """The package code a node uses: (path, name) of each function, class or constant it names."""
    _, defs, constants, names, modules = _module(path)
    owner = name.split('.')[0] if '.' in name else None
    found = set()
    for item in ast.walk(node):
        if isinstance(item, ast.Name):
            if item.id in defs or item.id in constants:
                found.add((path, item.id))
            elif item.id in names:
                found.add(names[item.id])
        elif isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name):
            if item.value.id in modules:
                found.add((modules[item.value.id], item.attr))
            elif item.value.id == 'self' and owner and isinstance(defs.get(owner), ast.ClassDef):
                if any(getattr(m, 'name', None) == item.attr for m in defs[owner].body):
                    found.add((path, f'{owner}.{item.attr}'))
    return found


def code_hash(target):
    """sha256 of a module ('contracts/schema.py') or of one function or class in it
    ('pipeline/agent.py:FacadeExtractionAgent._read_visual') together with all the package code it uses,
    docstrings, comments and layout excluded."""
    path, _, name = target.partition(':')
    seen, pending, parts = set(), [(path, name)], []
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        try:
            node = _node(*key)
        except (StopIteration, AttributeError, FileNotFoundError):
            continue  # a name re-exported or defined at run time: nothing more to pin
        if node is None:
            continue
        where = '' if key[0] == path else key[0]  # the target's own file is named by its role, not its path
        parts.append(f'{where}:{key[1]}=' + ast.dump(_without_docstrings(deepcopy(node)), include_attributes=False))
        pending.extend(_uses(*key, node))
    return hashlib.sha256('\n'.join(sorted(parts)).encode()).hexdigest()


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
