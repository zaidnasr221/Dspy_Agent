"""The run's job store: which stage outputs are already read, from which inputs, and with what result.

One JSON file (work/jobs.json), written atomically after every change and shared by every worker thread
under one lock; the run's .agent.lock keeps it to one process. A job's spec holds its inputs (with their
sha256, including the stage's reading contract), its dependencies and its parameters: a committed output
is reused only while that spec, its inputs and its outputs are unchanged, so nothing read with another
prompt, schema or model is ever reused (core/reading_contract.py).
"""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import tempfile
import threading
import traceback

from facade_dspy.core.storage import dump

QUEUE_VERSION = '2.0-portable'
WORKER_VERSION = 'dspy-claude-code-1'  # part of every spec: renaming it would invalidate every saved run
STORE_VERSION = 1


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def legacy_spec(spec):
    """A spec written while checkpoints depended on the bytes of source files (before reading contracts):
    such a run cannot be verified and is refused (start a new --out)."""
    return 'worker_code_sha256' in spec or any(ref.startswith('code:') for ref in spec.get('inputs', {}))


class WorkQueue:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.workspace = self.root.parent
        self.root.mkdir(parents=True, exist_ok=True)
        self.file = self.root / 'jobs.json'
        if not self.file.exists() and (self.root / 'queue.sqlite').exists():
            raise ValueError(
                'This run was written by the earlier SQLite queue and cannot be resumed. Its saved readings are '
                'kept: replay them with --replay --reuse <this run folder>, or use a new --out to read again.'
            )
        self.lock = threading.RLock()
        self.saved = self.file.read_text(encoding='utf-8') if self.file.exists() else None
        stored = json.loads(self.saved) if self.saved else {'version': STORE_VERSION, 'jobs': {}}
        if stored.get('version') != STORE_VERSION:
            raise ValueError(f'{self.file} was written by another version of the job store; use a new --out')
        self.jobs = stored['jobs']
        self.legacy_jobs = []
        self.unsaved = False

    def _save(self):
        """Write the store atomically (under self.lock). If it cannot be written, the store in memory goes
        back to what is on disk, so a failed change is never written later by another save."""
        try:
            text = json.dumps({'version': STORE_VERSION, 'jobs': self.jobs}, ensure_ascii=False, allow_nan=False)
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.root, delete=False) as f:
                f.write(text)
            os.replace(f.name, self.file)
        except BaseException:
            self.jobs = json.loads(self.saved)['jobs'] if self.saved else {}
            raise
        self.saved, self.unsaved = text, False

    def ref(self, path):
        path = Path(path).resolve()
        if path.is_relative_to(self.workspace):
            return 'run:' + path.relative_to(self.workspace).as_posix()
        raise ValueError('Copy evidence into the document workspace before registering it')

    def path(self, ref):
        kind, relative = ref.split(':', 1)
        if kind != 'run':
            raise ValueError('Historical checkpoint path; import evidence into a new run instead')
        from facade_dspy.core.storage import safe_path

        return safe_path(self.workspace, relative)

    def _unchanged(self, files):
        return all(self.path(ref).exists() and digest(self.path(ref)) == sha for ref, sha in files.items())

    # --- what a job is ------------------------------------------------------------------------------

    def status(self, job_id):
        """The job's status (pending, running, completed, needs_review, failed, stale), None if unknown."""
        job = self.jobs.get(job_id)
        return job['status'] if job else None

    def spec(self, job_id):
        return deepcopy(self.jobs[job_id]['spec'])

    def last_attempt(self, job_id):
        attempts = self.jobs.get(job_id, {}).get('attempts') or []
        return attempts[-1] if attempts else None

    def failed_jobs(self):
        """(job id, subject) of every failed job, by id."""
        with self.lock:
            return sorted((j, job['subject']) for j, job in self.jobs.items() if job['status'] == 'failed')

    def descendants(self, job_id):
        found, pending = set(), [job_id]
        while pending:
            parent = pending.pop()
            for j, job in list(self.jobs.items()):
                if parent in job['spec']['dependencies'] and j not in found:
                    found.add(j)
                    pending.append(j)
        return found

    # --- changing it --------------------------------------------------------------------------------

    def register(self, job_id, stage, subject, inputs, dependencies=(), params=None):
        # No source-file hash here: a stage's reading contract (run/contracts) carries what decides its result.
        spec = {
            'version': QUEUE_VERSION,
            'worker_version': WORKER_VERSION,
            'stage': stage,
            'subject': subject,
            'inputs': {self.ref(p): digest(p) for p in inputs},
            'dependencies': sorted(dependencies),
            'params': params or {},
        }
        hashed = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
        with self.lock:
            old = self.jobs.get(job_id)
            if old and old['spec_hash'] == hashed:
                return  # nothing changes, running or not
            if old and old['status'] == 'running':
                raise RuntimeError(f'Cannot change running job {job_id}')
            if old and legacy_spec(old['spec']):
                raise ValueError(
                    f'Checkpoint {job_id} was written before reading contracts and cannot be verified. '
                    'Preserve this run and use a new --out to read again.'
                )
            below = self.descendants(job_id) if old else set()  # a new job has no descendants yet
            for dep in dependencies:
                if dep == job_id or dep not in self.jobs:
                    raise ValueError(f'Missing or self dependency: {dep}')
                if dep in below:  # an existing job must not get a dependency cycle
                    raise ValueError('Dependency cycle')
            if old:
                self._invalidate(job_id)
                old.update(spec=spec, spec_hash=hashed, stage=stage, subject=subject, updated_at=stamp())
            else:
                self.jobs[job_id] = dict(
                    stage=stage, subject=subject, status='pending', spec=spec, spec_hash=hashed, attempts=[]
                )
                self.jobs[job_id]['updated_at'] = stamp()
            # Saved with the next change: if the process stops first, the next run registers it again
            # (registering is idempotent, and a changed spec is invalidated again).
            self.unsaved = True

    def _invalidate(self, job_id):
        affected = {job_id} | self.descendants(job_id)
        if any(self.jobs[j]['status'] == 'running' for j in affected):
            raise RuntimeError('Cannot invalidate a running job or its inputs')
        for j in affected:
            self.jobs[j].update(status='stale', updated_at=stamp())

    def invalidate(self, job_id, reason=None):
        with self.lock:
            if job_id not in self.jobs:
                raise KeyError(job_id)
            self._invalidate(job_id)
            self._save()

    def retry(self, job_id):
        with self.lock:
            if self.status(job_id) not in ('failed', 'stale'):
                raise ValueError('Retry only failed/stale jobs; invalidate completed jobs first')
            self.jobs[job_id].update(status='pending', updated_at=stamp())
            self._save()

    def recover(self):
        """Fail the jobs a stopped process left running (kill, power loss): called under the run's controller
        lock, so no other worker can be alive. Their attempt is 'interrupted', so the next run retries it."""
        with self.lock:
            stopped = [j for j, job in self.jobs.items() if job['status'] == 'running']
            for j in stopped:
                attempt = self.last_attempt(j)
                if attempt and attempt['status'] == 'running':
                    attempt.update(
                        status='interrupted', finished_at=stamp(), error='Process stopped; retried on the next run'
                    )
                self.jobs[j].update(status='failed', updated_at=stamp())
            if stopped:
                self._save()
            return len(stopped)

    def run(self, job_id, handler):
        """Run a pending job: handler(spec) returns {'outputs': [paths], 'status': ..., ...}. Its outputs are
        committed with their sha256 only if its inputs did not change meanwhile; any exception fails it."""
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job['status'] != 'pending':
                raise ValueError(f'Job is not pending: {job_id}')
            spec = deepcopy(job['spec'])  # the handler gets a copy: it never changes the stored spec
            for dep in spec['dependencies']:
                if self.status(dep) != 'completed':
                    raise ValueError(f'Unfinished dependency: {dep}')
            if not self._unchanged(spec['inputs']):
                raise ValueError(f'Input changed; reseed before running: {job_id}')
            attempt = dict(ordinal=len(job['attempts']) + 1, status='running', started_at=stamp())
            job['attempts'].append(attempt)
            job.update(status='running', updated_at=stamp())
            self._save()
        try:
            result = handler(spec)
            status = result.get('status', 'completed')
            if status not in ('completed', 'needs_review'):
                raise ValueError('Invalid handler completion state')
            outputs = {self.ref(p): digest(p) for p in result.get('outputs', [])}
            if not self._unchanged(spec['inputs']):
                raise RuntimeError('Input changed during execution; output not committed')
            kept = json.loads(json.dumps({k: v for k, v in result.items() if k != 'outputs'}, default=str))
            with self.lock:
                job, attempt = self._own(job_id, attempt)
                attempt.update(
                    status=status,
                    finished_at=stamp(),
                    result=kept,
                    new_api_cost_usd=result.get('new_api_cost_usd', 0.0),
                )
                job.update(
                    status=status,
                    outputs=outputs,
                    dependency_specs={dep: self.jobs[dep]['spec_hash'] for dep in spec['dependencies']},
                    updated_at=stamp(),
                )
                self._save()
        except BaseException as exc:  # KeyboardInterrupt too: never leave the job 'running'
            error = {'type': type(exc).__name__, 'message': str(exc), 'traceback': traceback.format_exc()}
            with self.lock:
                job, attempt = self._own(job_id, attempt, required=False)
                if job is not None:
                    attempt.update(status='failed', finished_at=stamp(), error=error)
                    job.update(status='failed', updated_at=stamp())
                    self._save()
            raise

    def _own(self, job_id, attempt, required=True):
        """(job, attempt) as the store holds them now (a failed save reloads it), while that attempt is
        still this run's; else an error, or (None, None) with required=False."""
        job = self.jobs.get(job_id)
        current = (job or {}).get('attempts') or [{}]
        if job and job['status'] == 'running' and current[-1].get('ordinal') == attempt['ordinal']:
            return job, current[-1]
        if required:
            raise RuntimeError(f'{job_id} is no longer run by this attempt; its output is not committed')
        return None, None

    # --- reading it ---------------------------------------------------------------------------------

    def committed_json(self, job_id, path):
        """The committed output at path, or None while the job has none; an output changed since its commit
        is an error, never reused."""
        job = self.jobs.get(job_id)
        if not job or job['status'] != 'completed':
            return None
        expected = job.get('outputs', {}).get(self.ref(path))
        if expected is None:
            raise ValueError(f'Committed job {job_id} does not cover {Path(path).name}')
        content = Path(path).read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f'Committed output changed for {job_id}')
        return json.loads(content)

    def job_failure(self, job_id):
        """Why a job has no committed result: its status and, when its last attempt failed, the error type
        and message (the traceback stays in jobs.json)."""
        if job_id not in self.jobs:
            return {'job_status': 'not_registered'}
        found = {'job_status': self.status(job_id)}
        error = (self.last_attempt(job_id) or {}).get('error')
        if isinstance(error, dict):
            found.update(error_type=error.get('type'), error_message=(error.get('message') or '')[:500])
        return found

    def audit(self, *, preserve=False):
        """Committed jobs whose spec is legacy, or whose inputs, outputs or dependencies changed since their
        commit (listed in legacy_jobs / returned); with preserve=False they are invalidated."""
        changed, self.legacy_jobs = [], []
        with self.lock:
            jobs = list(self.jobs.items())
        for j, job in jobs:
            if job['status'] not in ('completed', 'needs_review'):
                continue
            if legacy_spec(job['spec']):
                self.legacy_jobs.append(j)
                changed.append(j)
                continue
            dependencies = job.get('dependency_specs', {})
            if (
                not self._unchanged(job['spec']['inputs'])
                or not self._unchanged(job.get('outputs', {}))
                or any(self.jobs.get(dep, {}).get('spec_hash') != sha for dep, sha in dependencies.items())
                or any(self.status(dep) != 'completed' for dep in dependencies)
            ):
                changed.append(j)
        if not preserve:
            with self.lock:
                for j in changed:
                    self._invalidate(j)
                self._save()
        return changed

    def snapshot(self):
        """Readable views of the store: queue.json (jobs, counts by stage), attempts.json, progress.json."""
        with self.lock:
            rows = [
                dict(id=j, **{k: v for k, v in job.items() if k != 'attempts'}, spec_json=json.dumps(job['spec']))
                for j, job in sorted(self.jobs.items())
            ]
            attempts = [dict(job_id=j, **a) for j, job in sorted(self.jobs.items()) for a in job['attempts']]
            if self.unsaved:
                self._save()
        counts = {}
        for row in rows:
            counts.setdefault(row['stage'], {})
            counts[row['stage']][row['status']] = counts[row['stage']].get(row['status'], 0) + 1
        for row in rows:
            row['spec'] = row.pop('spec_json')  # as a JSON string, as before
        dump(self.root / 'queue.json', {'jobs': rows, 'by_stage': counts})
        dump(self.root / 'attempts.json', attempts)
        dump(
            self.root / 'progress.json',
            {
                'by_stage': counts,
                'engineering_approval_count': 0,
                'meaning': 'A completed extraction job contains a proposal, not engineering approval.',
            },
        )
        return counts
