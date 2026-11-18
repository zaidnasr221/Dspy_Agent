"""Rewrite the committed specs of a finished run, to simulate checkpoints written by older code."""

import hashlib
import json

from facade_dspy.core import legacy_checkpoints
from facade_dspy.core.queue import WorkQueue, digest
from facade_dspy.core.storage import dump, read

# Source files each stage's checkpoints listed before reading contracts (the default openai backend).
LEGACY_CODE = {
    'local_index': ['source.py'],
    'document_identity': ['program.py', 'model.py', 'tool_protocol.py', 'schema.py', 'openai_api.py'],
    'region_extraction': [
        'openai_api.py',
        'program.py',
        'dspy_steps.py',
        'schema.py',
        'normalize.py',
        'source.py',
        'claude_tool.py',
        'opencode_tool.py',
        'model.py',
        'tool_protocol.py',
        'budget.py',
        'importer.py',
        'rules.py',
        'knowledge/system_profiles.json',
        'knowledge/classes.json',
        'knowledge/spacing_notation.json',
        'knowledge/catalogue_conventions.json',
        'knowledge/numbers.py',
    ],
    'selected_source_verification': ['program.py'],
    'relationship_verification': ['program.py', 'rules.py'],
}


def last(name):
    """sha256 of a source file as the last code before reading contracts had it (99083d7^), the hash a
    real legacy run recorded; never today's file, which has changed since."""
    return legacy_checkpoints.LAST_SOURCE_HASHES['code:' + name][0]


def as_legacy(spec):
    """The spec this job had when checkpoints hashed source files: the files of its stage instead of the
    stage contract, plus the queue worker's own hash, as the last code before contracts recorded them."""
    spec['inputs'] = {ref: sha for ref, sha in spec['inputs'].items() if not ref.startswith('run:contracts/')}
    spec['inputs'].update({'code:' + name: last(name) for name in LEGACY_CODE[spec['stage']]})
    spec['worker_code_sha256'] = last('queue.py')


def contracts_unchanged_since_legacy(monkeypatch, run_path):
    """Pretend no stage contract changed since contracts were introduced (FIRST_CONTRACTS = this run's
    contracts), the only case where a legacy checkpoint may be migrated."""
    first, requests = {}, {}
    for path in (run_path / 'contracts').glob('*.json'):
        saved = read(path)
        first[saved['stage']] = {
            key: saved[key] for key in ('stage_version', 'prompt_sha256', 'schema_sha256', 'knowledge')
        }
        requests[saved['backend']] = saved['backend_request_version']
    monkeypatch.setattr(legacy_checkpoints, 'FIRST_CONTRACTS', first)
    monkeypatch.setattr(legacy_checkpoints, 'FIRST_BACKEND_REQUEST_VERSIONS', requests)


def rewrite_specs(work, change, stages=('region_extraction',), audit=False):
    """Apply change(spec) to every job of these stages and to its last checkpoint receipt, then keep the
    dependants' receipts consistent with the rewritten checkpoints, as in a real historical run.
    audit=True also checks that the rewritten run passes the queue's own checkpoint audit."""
    queue = WorkQueue(work)
    try:
        marks = ','.join('?' * len(stages))
        for row in queue.db.execute(f'SELECT id,spec FROM jobs WHERE stage IN ({marks})', stages).fetchall():
            spec = json.loads(row['spec'])
            change(spec)
            encoded = json.dumps(spec, sort_keys=True)
            queue.db.execute(
                'UPDATE jobs SET spec=?,spec_hash=? WHERE id=?',
                (encoded, hashlib.sha256(encoded.encode()).hexdigest(), row['id']),
            )
            checkpoint = queue.db.execute(
                'SELECT checkpoint FROM attempts WHERE job_id=? ORDER BY ordinal DESC LIMIT 1', (row['id'],)
            ).fetchone()
            if checkpoint and checkpoint[0]:
                receipt = read(queue.path(checkpoint[0]))
                receipt['spec'] = spec
                dump(queue.path(checkpoint[0]), receipt)
        # Dependencies form a shallow tree (index -> extraction -> checks); a few passes settle it.
        for _ in range(3):
            for row in queue.db.execute("SELECT checkpoint FROM attempts WHERE status='completed'").fetchall():
                receipt = read(queue.path(row['checkpoint']))
                for dep in receipt.get('dependency_checkpoint_hashes', {}):
                    latest = queue.db.execute(
                        "SELECT checkpoint FROM attempts WHERE job_id=? AND status='completed' "
                        "ORDER BY ordinal DESC LIMIT 1",
                        (dep,),
                    ).fetchone()[0]
                    receipt['dependency_checkpoint_hashes'][dep] = digest(queue.path(latest))
                dump(queue.path(row['checkpoint']), receipt)
        queue.db.commit()
        if audit:
            assert queue.audit(preserve=True) == []
    finally:
        queue.db.close()


def rewrite_region_specs(work, change, audit=False):
    rewrite_specs(work, change, audit=audit)


def legacy_run(work, extra=None, audit=False):
    """Turn a finished run into one written before reading contracts (every stage), then apply extra(spec)."""

    def change(spec):
        as_legacy(spec)
        if extra:
            extra(spec)

    rewrite_specs(work, change, stages=tuple(LEGACY_CODE), audit=audit)
