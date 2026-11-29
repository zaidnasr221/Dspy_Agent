"""Atomic UTF-8 output and content hashes; no provider or document globals."""

from pathlib import Path
import hashlib
import json
import os
import tempfile
from time import sleep

def dump(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as f:
        f.write(data)
        temp = Path(f.name)
    try:
        for attempt in range(25):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                if os.name != 'nt' or attempt == 24:
                    raise
                # A concurrent Windows reader (a worker, an antivirus or search indexer scanning the file just
                # written) can hold the file for a while: wait up to about 10 s in all before giving up.
                sleep(min(0.05 * (attempt + 1), 0.5))
    finally:
        temp.unlink(missing_ok=True)

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def intermediate(folder, name):
    """Path of an intermediate dataset in a results folder: data/internal/<name>.json, or the
    data/<name>.json location used by results exported before data/ held only the deliverables."""
    current = Path(folder) / 'data' / 'internal' / f'{name}.json'
    legacy = Path(folder) / 'data' / f'{name}.json'
    return current if current.exists() or not legacy.exists() else legacy

def filehash(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def objecthash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()

def safe_path(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Path leaves its document workspace')
    return path

def published_directory(run):
    """Pin the current generation, with a fallback for historical bundles."""
    run = Path(run).resolve()
    pointer = run / 'publication.json'
    if not pointer.exists():
        return run
    snapshot = safe_path(run, read(pointer)['snapshot'])
    if snapshot.parent != (run / 'snapshots') or not (snapshot / 'document.json').is_file():
        raise ValueError('Invalid publication pointer')
    return snapshot

def result_path(run, unit):
    return run / 'proposals' / (objecthash(unit['unit_id'])[:24] + '.json')
