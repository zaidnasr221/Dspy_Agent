"""Rewrite the committed region specs of a finished run, to simulate checkpoints written by older code."""
import hashlib
import json

from facade_dspy.core.queue import WorkQueue, digest
from facade_dspy.core.storage import dump, read


def rewrite_region_specs(work, change, audit=False):
    """Apply change(spec) to every region_extraction job and to its last checkpoint receipt, then keep the
    dependants' receipts consistent with the rewritten checkpoints, as in a real historical run.
    audit=True also checks that the rewritten run passes the queue's own checkpoint audit."""
    queue = WorkQueue(work)
    try:
        for row in queue.db.execute("SELECT id,spec FROM jobs WHERE stage='region_extraction'").fetchall():
            spec = json.loads(row['spec'])
            change(spec)
            encoded = json.dumps(spec, sort_keys=True)
            queue.db.execute('UPDATE jobs SET spec=?,spec_hash=? WHERE id=?',
                             (encoded, hashlib.sha256(encoded.encode()).hexdigest(), row['id']))
            checkpoint = queue.db.execute('SELECT checkpoint FROM attempts WHERE job_id=? ORDER BY ordinal DESC LIMIT 1',
                                          (row['id'],)).fetchone()[0]
            receipt = read(queue.path(checkpoint))
            receipt['spec'] = spec
            dump(queue.path(checkpoint), receipt)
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
