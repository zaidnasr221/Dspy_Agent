"""Publish complete evidence snapshots from durable queue commits."""

from pathlib import Path
import os
import shutil
import tempfile
import uuid

from facade_dspy.core.storage import dump, filehash, objecthash, read, safe_path, published_directory


def copy_file(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def mirror_legacy_paths(snapshot, run, previous):
    """Keep legacy root paths available for callers that predate snapshots."""
    for name in (
        'coverage.json',
        'cost_summary.json',
        'document.json',
        'components.json',
        'review.html',
        'article_table_summary.md',
    ):
        mirror_file(snapshot / name, run / name)
    for name in ('data', 'full', 'crops'):
        for source in (snapshot / name).rglob('*'):
            if source.is_file():
                mirror_file(source, run / source.relative_to(snapshot))
    if previous != run.resolve():
        for old in (previous / 'full/pages').glob('*.json'):
            relative = old.relative_to(previous)
            if not (snapshot / relative).exists():
                (run / relative).unlink(missing_ok=True)


# Snapshots kept after a successful publish: the current one and the one before it, so a tool still
# reading the previous generation (dspy_steps, --reuse) is not cut off mid-read. Older ones are deleted.
KEEP_SNAPSHOTS = 2


def snapshot_time(folder):
    manifest = folder / 'replay_manifest.json'
    return (manifest if manifest.is_file() else folder).stat().st_mtime_ns


def prune_snapshots(run, current, previous, keep=KEEP_SNAPSHOTS):
    """Delete all but the newest `keep` snapshots after a successful publish; the current and the
    previous one are never deleted. A failure (a file still open on Windows) only prints a warning:
    the run's results are already published, and the next publish tries again. Returns what was deleted."""
    folders = sorted((p for p in (run / 'snapshots').iterdir() if p.is_dir()), key=snapshot_time, reverse=True)
    protected = {current.resolve(), Path(previous).resolve()}
    kept = [p for p in folders if p.resolve() in protected]
    kept += [p for p in folders if p.resolve() not in protected][: max(0, keep - len(kept))]
    deleted = []
    for folder in folders:
        if folder in kept:
            continue
        try:
            shutil.rmtree(folder)
            deleted.append(folder.name)
        except OSError as exc:
            print(f'[publication] Old snapshot {folder.name} not deleted: {exc}', flush=True)
    return deleted


def mirror_file(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as stream, tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        shutil.copyfileobj(stream, temp)
    try:
        os.replace(temp.name, target)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def missing_regions(run, missing):
    """Leaf regions without a reading and why: job_status 'failed' or 'stale' with the error type and
    message of the last attempt, or 'pending' when the run stopped before reading it. With --target-pages,
    only regions of the pages in scope (target and support pages) are listed."""
    if (run / 'catalogue_scope.json').is_file():
        scope = read(run / 'catalogue_scope.json')
        pages = set(scope['target_pages']) | {
            item['pdf_page'] for items in scope.get('support', {}).values() for item in items
        }
        missing = [item for item in missing if item['pdf_page'] in pages]
    return sorted(missing, key=lambda item: (item['pdf_page'], item['unit_id']))


def publish(run, queue, units, identity, status, costs, compare):
    """Stage outputs under the controller's run lock, then advance one pointer."""
    from facade_dspy.output.export import export

    previous = published_directory(run)
    snapshot = run / 'snapshots' / uuid.uuid4().hex
    snapshot.mkdir(parents=True)
    for name in ('source.json', 'source.pdf', 'reference_index.json'):
        copy_file(run / name, snapshot / name)
    for page in read(snapshot / 'reference_index.json'):
        number = page['pdf_page']
        for name in (f'index/p{number:04}.json', f'images/p{number:04}.png'):
            copy_file(run / name, snapshot / name)
    parents = {unit['parent'] for unit in units if unit['parent']}
    missing = []  # leaf regions without a committed reading, with the reason (coverage.json)
    for unit in units:
        uid = unit['unit_id']
        if uid in parents:
            continue
        filename = objecthash(uid)[:24] + '.json'
        for stage, directory in (
            ('extract', 'proposals'),
            ('source_review', 'reviews'),
            ('relation_check', 'verifications'),
        ):
            relative = Path(directory) / filename
            record = queue.committed_json(uid + ':' + stage, run / relative)
            if record is None:
                if stage == 'extract':
                    missing.append(dict(pdf_page=unit['pdf_page'], unit_id=uid, **queue.job_failure(uid + ':extract')))
                continue
            if stage == 'extract' and record['unit'] != unit:
                raise ValueError(f'Committed proposal scope changed for {uid}')
            if stage in ('source_review', 'relation_check') and record['unit_id'] != uid:
                raise ValueError(f'Committed review scope changed for {uid}')
            dump(snapshot / relative, record)
            original = record.get('metadata', {}).get('original_proposal')
            if original:
                source = safe_path(run, original)
                copy_file(source, snapshot / source.relative_to(run))
            receipt = (
                record.get('metadata', {}).get('tool_receipt', {})
                if stage == 'extract'
                else record.get('tool_receipt', {})
            )
            for response in (receipt, record.get('feedback_receipt', {})):
                for field in ('raw_response', 'read_validation'):
                    if response.get(field):
                        raw = safe_path(run, response[field])
                        copy_file(raw, snapshot / raw.relative_to(run))
            if stage == 'extract':
                for trace in record.get('metadata', {}).get('fixing_traces', []):
                    for path in [trace['receipt'], *trace.get('artifacts', [])]:
                        artifact = safe_path(run, path)
                        copy_file(artifact, snapshot / artifact.relative_to(run))
    for name in (
        'model_selection.json',
        'cost_ledger.json',
        'units.json',
        'pilot_validation.json',
        'catalogue_scope.json',
    ):
        if (run / name).is_file():
            copy_file(run / name, snapshot / name)
    coverage = export(snapshot, units, identity, status, costs, compare)
    coverage['missing_regions'] = missing_regions(run, missing)
    dump(snapshot / 'coverage.json', coverage)
    files = [snapshot / name for name in ('document.json', 'units.json') if (snapshot / name).is_file()]
    for directory in ('proposals', 'reviews', 'verifications', 'imported_originals', 'raw_responses', 'fixing_traces'):
        files.extend(p for p in (snapshot / directory).rglob('*') if p.is_file())
    dump(
        snapshot / 'replay_manifest.json',
        dict(version=1, files={p.relative_to(snapshot).as_posix(): filehash(p) for p in sorted(files)}),
    )
    dump(run / 'publication.json', {'version': 1, 'snapshot': snapshot.relative_to(run).as_posix()})
    try:
        mirror_legacy_paths(snapshot, run, previous)
    except OSError as exc:
        print(f'[publication] Snapshot published. Legacy path refresh failed: {exc}', flush=True)
    prune_snapshots(run, snapshot, previous)
    return coverage, snapshot
