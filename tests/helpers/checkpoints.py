"""Rewrite the committed specs of a finished run, to simulate checkpoints written by older code."""
import hashlib
import json

from facade_dspy.core.code_refs import code_file, code_path
from facade_dspy.core.queue import WorkQueue, digest
from facade_dspy.core.storage import dump, read

# Source files each stage's checkpoints listed before reading contracts (the default openai backend).
LEGACY_CODE = {
    'local_index': ['source.py'],
    'document_identity': ['program.py', 'model.py', 'tool_protocol.py', 'schema.py', 'openai_api.py'],
    'region_extraction': ['openai_api.py', 'program.py', 'dspy_steps.py', 'schema.py', 'normalize.py', 'source.py',
                          'claude_tool.py', 'opencode_tool.py', 'model.py', 'tool_protocol.py', 'budget.py', 'importer.py',
                          'rules.py', 'knowledge/system_profiles.json', 'knowledge/classes.json',
                          'knowledge/spacing_notation.json', 'knowledge/catalogue_conventions.json', 'knowledge/numbers.py'],
    'selected_source_verification': ['program.py'],
    'relationship_verification': ['program.py', 'rules.py'],
}


def as_legacy(spec):
    """The spec this job had when checkpoints hashed source files: the files of its stage instead of the
    stage contract, plus the queue worker's own hash. Hashes are those of the current files."""
    spec['inputs'] = {ref: sha for ref, sha in spec['inputs'].items() if not ref.startswith('run:contracts/')}
    spec['inputs'].update({'code:' + name: digest(code_file(name)) for name in LEGACY_CODE[spec['stage']]})
    spec['worker_code_sha256'] = digest(code_path('code:queue.py'))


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
            queue.db.execute('UPDATE jobs SET spec=?,spec_hash=? WHERE id=?',
                             (encoded, hashlib.sha256(encoded.encode()).hexdigest(), row['id']))
            checkpoint = queue.db.execute('SELECT checkpoint FROM attempts WHERE job_id=? ORDER BY ordinal DESC LIMIT 1',
                                          (row['id'],)).fetchone()
            if checkpoint and checkpoint[0]:
                receipt = read(queue.path(checkpoint[0]))
                receipt['spec'] = spec
                dump(queue.path(checkpoint[0]), receipt)
        # Dependencies form a shallow tree (index -> extraction -> checks); a few passes settle it.
        for _ in range(3):
            for row in queue.db.execute("SELECT checkpoint FROM attempts WHERE status='completed'").fetchall():
                receipt = read(queue.path(row['checkpoint']))
                for dep in receipt.get('dependency_checkpoint_hashes', {}):
                    latest = queue.db.execute("SELECT checkpoint FROM attempts WHERE job_id=? AND status='completed' "
                                              "ORDER BY ordinal DESC LIMIT 1", (dep,)).fetchone()[0]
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
